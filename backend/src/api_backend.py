import os
import re
import uuid
import shutil
import logging
import tempfile
import urllib.request
from pathlib import Path
from datetime import datetime, timezone
from contextlib import asynccontextmanager
from typing import List, Optional, Dict, Any

from fastapi import FastAPI, File, UploadFile, HTTPException, BackgroundTasks, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .reference_extractor import ThesisReferenceExtractor, ExtractorConfig
from .reference_validator import ReferenceValidator, ValidationConfig
from .reference_scorer import ReferenceScorer
from .models import Reference

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

MAX_FILE_SIZE_BYTES = int(os.getenv("MAX_FILE_SIZE_MB", "50")) * 1024 * 1024
MAX_JOBS = int(os.getenv("MAX_JOBS", "200"))
JOB_TTL_SECONDS = int(os.getenv("JOB_TTL_SECONDS", str(3600)))  # 1 hour

_raw_origins = os.getenv(
    "ALLOWED_ORIGINS",
    "http://localhost:5173,http://localhost:3000,http://127.0.0.1:5173,http://127.0.0.1:3000"
)
ALLOWED_ORIGINS: List[str] = [o.strip() for o in _raw_origins.split(",") if o.strip()]

_EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


def _is_valid_email(email: str) -> bool:
    return bool(_EMAIL_RE.match(email))


jobs: Dict[str, Dict[str, Any]] = {}


def _evict_old_jobs() -> None:
    """Remove jobs older than JOB_TTL_SECONDS and enforce MAX_JOBS cap."""
    now = datetime.now(timezone.utc).timestamp()
    stale = [
        jid for jid, job in jobs.items()
        if (now - _job_ts(job)) > JOB_TTL_SECONDS
    ]
    for jid in stale:
        _cleanup_job(jid)

    if len(jobs) >= MAX_JOBS:
        sorted_ids = sorted(jobs, key=lambda jid: _job_ts(jobs[jid]))
        for jid in sorted_ids[:len(jobs) - MAX_JOBS + 1]:
            _cleanup_job(jid)


def _job_ts(job: Dict[str, Any]) -> float:
    try:
        return datetime.fromisoformat(job['created_at']).timestamp()
    except Exception:
        return 0.0


def _cleanup_job(job_id: str) -> None:
    job = jobs.pop(job_id, None)
    if job:
        pdf_path = job.get('pdf_path')
        if pdf_path and os.path.exists(pdf_path):
            try:
                os.unlink(pdf_path)
            except Exception as e:
                logger.warning(f"Failed to delete PDF for job {job_id}: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("API server started")
    logger.info("Checking Grobid status...")
    if check_grobid_running():
        logger.info("Grobid is running")
    else:
        logger.warning("Grobid is not running!")
    yield
    logger.info("API server shutting down — cleaning up jobs...")
    for job_id in list(jobs.keys()):
        _cleanup_job(job_id)


app = FastAPI(
    title="Reference Extraction API",
    description="",
    version="1",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class UploadResponse(BaseModel):
    job_id: str
    status: str
    message: str


class JobStatusResponse(BaseModel):
    job_id: str
    status: str
    progress: int
    message: str
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None


class HealthResponse(BaseModel):
    status: str
    grobid: str
    timestamp: str


def check_grobid_running() -> bool:
    try:
        urllib.request.urlopen("http://grobid:8070/api/isalive", timeout=2)
        return True
    except Exception:
        return False


async def process_pdf_job(
    job_id: str,
    pdf_path: str,
    email: Optional[str],
    validate: bool,
    filename: str
):
    try:
        jobs[job_id]['status'] = 'processing'
        jobs[job_id]['progress'] = 10
        jobs[job_id]['message'] = 'Extracting references from PDF...'

        logger.info(f"Job {job_id}: Starting extraction for {filename}")

        temp_dir = tempfile.mkdtemp()
        try:
            temp_pdf = os.path.join(temp_dir, filename)
            shutil.copy2(pdf_path, temp_pdf)

            jobs[job_id]['progress'] = 20
            extractor = ThesisReferenceExtractor(ExtractorConfig(
                input_dir=temp_dir,
                output_dir=temp_dir,
                n=8,
                consolidate_citations=True
            ))

            batch = extractor.extract_batch()
            stem = Path(filename).stem
            references = batch.get(stem, [])

            logger.info(f"Job {job_id}: Extracted {len(references)} references")

            jobs[job_id]['progress'] = 40
            jobs[job_id]['message'] = f'Extracted {len(references)} references'

            validation_results = [None] * len(references)
            if validate and email and len(references) > 0:
                jobs[job_id]['progress'] = 50
                jobs[job_id]['message'] = 'Validating references...'

                logger.info(f"Job {job_id}: Starting validation")

                val_config = ValidationConfig(
                    max_concurrent=20,
                    min_confidence=0.75,
                    enable_caching=True,
                    validate_year=True,
                    enable_deduplication=True,
                    use_tiered_matching=True,
                )

                async with ReferenceValidator(email=email, config=val_config) as validator:
                    validation_results = await validator.validate_references_batch(references)

                validated_count = sum(1 for v in validation_results if v)
                logger.info(f"Job {job_id}: Validated {validated_count}/{len(references)}")

                jobs[job_id]['progress'] = 70
                jobs[job_id]['message'] = f'Validated {validated_count} references'

            jobs[job_id]['progress'] = 80
            jobs[job_id]['message'] = 'Scoring references...'

            logger.info(f"Job {job_id}: Starting scoring")

            scorer = ReferenceScorer(enable_sjr=True)
            ref_dicts = [
                {
                    'title': r.title,
                    'authors': r.authors,
                    'year': r.year,
                    'doi': r.doi,
                    'journal': r.journal,
                    'publisher': r.publisher,
                    'issn': r.issn,
                }
                for r in references
            ]

            scores = scorer.score_references_batch(ref_dicts, validation_results)

            jobs[job_id]['progress'] = 90

            validated_count = sum(1 for v in validation_results if v)
            avg_score = sum(s.total_score for s in scores) / len(scores) if scores else 0

            grade_dist = {'A': 0, 'B': 0, 'C': 0, 'D': 0, 'F': 0}
            for score in scores:
                grade_dist[score.letter_grade] += 1
            sjr_counts = {'Q1': 0, 'Q2': 0, 'Q3': 0, 'Q4': 0, 'Not in SJR': 0}
            for score in scores:
                q = score.sjr_quartile
                if q in sjr_counts:
                    sjr_counts[q] += 1
                else:
                    sjr_counts['Not in SJR'] += 1

            result = {
                'filename': filename,
                'total_references': len(references),
                'validated_count': validated_count,
                'average_score': round(avg_score, 1),
                'grade_distribution': grade_dist,
                'sjr_distribution': sjr_counts,
                'references': [
                    {
                        'index': i + 1,
                        'title': r.title,
                        'authors': r.authors,
                        'year': r.year,
                        'doi': r.doi,
                        'journal': r.journal,
                        'publisher': r.publisher,
                        'issn': r.issn,
                        'score': {
                            'total': round(scores[i].total_score, 1),
                            'letter_grade': scores[i].letter_grade,
                            'completeness': round(scores[i].completeness, 1),
                            'recency': round(scores[i].recency, 1),
                            'quality': round(scores[i].quality, 1),
                            'verification': round(scores[i].verification, 1),
                            'sjr_quartile': scores[i].sjr_quartile,
                            'details': {
                                'completeness': scores[i].completeness_details,
                                'recency': scores[i].recency_details,
                                'quality': scores[i].quality_details,
                                'verification': scores[i].verification_details,
                            }
                        } if i < len(scores) else None,
                        'validation': {
                            'source': validation_results[i].source,
                            'confidence': round(validation_results[i].confidence, 2),
                            'doi': validation_results[i].doi,
                            'title': validation_results[i].title,
                            'year': validation_results[i].year,
                        } if validation_results[i] else None
                    }
                    for i, r in enumerate(references)
                ]
            }

            jobs[job_id]['status'] = 'completed'
            jobs[job_id]['progress'] = 100
            jobs[job_id]['message'] = 'Processing complete!'
            jobs[job_id]['result'] = result

            logger.info(f"Job {job_id}: Completed successfully")

        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    except Exception as e:
        logger.error(f"Job {job_id}: Failed with error: {str(e)}")
        jobs[job_id]['status'] = 'failed'
        jobs[job_id]['message'] = 'Processing failed'
        jobs[job_id]['error'] = str(e)
        jobs[job_id]['progress'] = 0


@app.get("/api/health", response_model=HealthResponse)
async def health_check():
    grobid_status = "online" if check_grobid_running() else "offline"
    return HealthResponse(
        status="healthy" if grobid_status == "online" else "degraded",
        grobid=grobid_status,
        timestamp=datetime.now(timezone.utc).isoformat()
    )


@app.post("/api/upload", response_model=UploadResponse)
async def upload_pdf(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    email: Optional[str] = Form(None),
    validate: bool = Form(False)
):
    if email and not _is_valid_email(email):
        raise HTTPException(status_code=400, detail="Invalid email format")

    if not file.filename.lower().endswith('.pdf'):
        raise HTTPException(status_code=400, detail="Only PDF files are allowed")

    if not check_grobid_running():
        raise HTTPException(
            status_code=503,
            detail="Grobid service is not running. Start with: docker run -p 8070:8070 grobid/grobid:latest-full"
        )

    if validate and not email:
        raise HTTPException(status_code=400, detail="Email is required when validation is enabled")

    content = await file.read(MAX_FILE_SIZE_BYTES + 1)
    if len(content) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File too large. Maximum allowed size is {MAX_FILE_SIZE_BYTES // (1024*1024)} MB."
        )

    if not content.startswith(b'%PDF'):
        raise HTTPException(status_code=400, detail="Uploaded file is not a valid PDF")

    _evict_old_jobs()

    job_id = str(uuid.uuid4())
    temp_pdf = tempfile.NamedTemporaryFile(delete=False, suffix='.pdf')
    try:
        temp_pdf.write(content)
        temp_pdf.close()

        jobs[job_id] = {
            'job_id': job_id,
            'status': 'pending',
            'progress': 0,
            'message': 'Job queued',
            'filename': file.filename,
            'created_at': datetime.now(timezone.utc).isoformat(),
            'pdf_path': temp_pdf.name,
            'validate': validate,
            'email': email
        }

        logger.info(f"Created job {job_id} for file {file.filename}")
        background_tasks.add_task(
            process_pdf_job,
            job_id,
            temp_pdf.name,
            email,
            validate,
            file.filename
        )

        return UploadResponse(
            job_id=job_id,
            status="queued",
            message="PDF uploaded successfully. Processing started."
        )

    except Exception as e:
        if os.path.exists(temp_pdf.name):
            try:
                os.unlink(temp_pdf.name)
            except Exception as cleanup_err:
                logger.warning(f"Failed to delete temp file: {cleanup_err}")
        logger.error(f"Upload failed: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Upload failed: {str(e)}")


@app.get("/api/job/{job_id}", response_model=JobStatusResponse)
async def get_job_status(job_id: str):
    if job_id not in jobs:
        raise HTTPException(status_code=404, detail="Job not found")

    job = jobs[job_id]
    return JobStatusResponse(
        job_id=job_id,
        status=job['status'],
        progress=job['progress'],
        message=job['message'],
        result=job.get('result'),
        error=job.get('error')
    )


@app.delete("/api/job/{job_id}")
async def delete_job(job_id: str):
    if job_id not in jobs:
        raise HTTPException(status_code=404, detail="Job not found")

    _cleanup_job(job_id)
    logger.info(f"Deleted job {job_id}")
    return {"message": "Job deleted successfully"}


@app.get("/api/jobs")
async def list_jobs():
    return {
        "total": len(jobs),
        "jobs": [
            {
                "job_id": job_id,
                "status": job['status'],
                "progress": job['progress'],
                "filename": job.get('filename'),
                "created_at": job.get('created_at')
            }
            for job_id, job in jobs.items()
        ]
    }


@app.exception_handler(Exception)
async def global_exception_handler(request, exc):
    logger.error(f"Unhandled exception: {str(exc)}")
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"}
    )
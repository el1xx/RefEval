import React, { useState, useEffect } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import Button from '../components/Button.jsx';
import { pollJobUntilComplete } from '../services/api.js';
import { saveResult } from '../services/storage.js';
import './Process.css';

function downloadJSON(data, filename) {
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename
    ? `${filename.replace(/\.pdf$/i, '')}_report.json`
    : 'report.json';
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

function Process() {
  const { state } = useLocation();
  const navigate = useNavigate();

  const [progress, setProgress] = useState(0);
  const [message, setMessage] = useState('Starting...');
  const [status, setStatus] = useState('Processing');
  const [results, setResults] = useState(null);
  const [error, setError] = useState(null);

  const { jobId, filename } = state || {};

  useEffect(() => {
    if (!jobId) { navigate('/'); return; }

    const processJob = async () => {
      try {
        const result = await pollJobUntilComplete(jobId, (prog, msg) => {
          setProgress(prog);
          setMessage(msg);
          if (prog < 30) setStatus('Extracting');
          else if (prog < 70) setStatus('Validating');
          else if (prog < 100) setStatus('Scoring');
          else setStatus('Finished');
        });
        setStatus('Finished');
        setResults(result);
        saveResult(result, filename);
      } catch (err) {
        setError(err.message);
        setStatus('Failed');
      }
    };

    processJob();
  }, [jobId, filename, navigate]);

  const totalReferences = results?.total_references || 0;
  const processedCount = progress === 100
    ? totalReferences
    : Math.floor((progress / 100) * totalReferences);
  const validatedCount = results?.validated_count || 0;
  const mistakeCount = results?.grade_distribution
    ? (results.grade_distribution.D || 0) + (results.grade_distribution.F || 0)
    : 0;
  const progressPercent = totalReferences > 0
    ? (processedCount / totalReferences) * 100
    : progress;

  const showResults = () =>
    navigate('/reference', { state: { result: results, filename } });

  const handleDownloadJSON = () => downloadJSON(results, filename);

  return (
    <div className="process-container">
      <div className="process-page-content">
        <h2>Processing: {filename}</h2>

        <div className="progress-section">
          <p className="progress-text">
            Processed references: {processedCount}/{totalReferences}
          </p>
          <div className="progress-bar-container">
            <div
              className="progress-bar-fill"
              style={{ width: `${progressPercent}%` }}
            >
              {Math.round(progressPercent)}%
            </div>
          </div>
          <p className="current-status">
            Current status: <strong>{status}</strong>
          </p>
          <p className="progress-message">{message}</p>
        </div>

        <div className="stats-section">
          <div className="stat-item">
            <span className="stat-label">Reference count:</span>
            <span className="stat-value">{totalReferences}</span>
          </div>
          <div className="stat-item">
            <span className="stat-label">Processed references count:</span>
            <span className="stat-value">{processedCount}</span>
          </div>
          <div className="stat-item">
            <span className="stat-label">Validated references:</span>
            <span className="stat-value">{validatedCount}</span>
          </div>
          <div className="stat-item">
            <span className="stat-label">Low quality (D/F grades):</span>
            <span className="stat-value mistake-value">{mistakeCount}</span>
          </div>
        </div>

        {error && <div className="error-message">{error}</div>}

        <div className="action-buttons-container">
          <Button
            className="button-primary"
            onClick={showResults}
            disabled={status !== 'Finished'}
          >
            Show Evaluation Results
          </Button>
          <Button
            className="button-primary download-btn"
            onClick={handleDownloadJSON}
            disabled={status !== 'Finished'}
          >
            Download report (JSON)
          </Button>
        </div>
      </div>
    </div>
  );
}

export default Process;
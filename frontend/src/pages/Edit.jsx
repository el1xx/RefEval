import React, { useState, useEffect, useRef } from 'react';
import { useLocation, useNavigate, useParams } from 'react-router-dom';
import Button from '../components/Button.jsx';
import ReferenceForm from '../components/ReferenceForm.jsx';
import { getCurrentResult, updateReference } from '../services/storage.js';
import './Edit.css';

function mapBackendToForm(ref) {
  if (!ref) return null;
  if (ref.name !== undefined) return ref;
  const score = ref.score || null;
  return {
    id: ref.index,
    name: ref.title || '',
    author: Array.isArray(ref.authors) ? ref.authors.join(', ') : (ref.authors || ''),
    type: ref.journal ? 'Journal Article' : (ref.publisher ? 'Book' : 'Unknown'),
    year: ref.year || '',
    doi: ref.doi || '',
    journal: ref.journal || ref.publisher || '',
    quality:      score ? `${Math.round(score.total)}/100 (${score.letter_grade})` : 'N/A',
    sjr:          score?.sjr_quartile || 'N/A',
    completeness: score ? `${Math.round(score.completeness)}/100 — ${score.details?.completeness || ''}` : 'N/A',
    recency:      score ? `${Math.round(score.recency)}/100 — ${score.details?.recency || ''}` : 'N/A',
    verification: score ? `${Math.round(score.verification)}/100 — ${score.details?.verification || ''}` : 'N/A',
    mistakesToCorrect: buildMistakes(ref),
    howToCorrect: buildCorrections(ref),
  };
}

function buildMistakes(ref) {
  const issues = [];
  if (!ref.title || ref.title.length < 10) issues.push('Missing or very short title');
  if (!ref.authors || ref.authors.length === 0) issues.push('Missing authors');
  if (!ref.year) issues.push('Missing publication year');
  if (!ref.doi) issues.push('Missing DOI');
  if (!ref.journal && !ref.publisher) issues.push('Missing journal or publisher');
  if (ref.score?.letter_grade === 'D' || ref.score?.letter_grade === 'F')
    issues.push(`Low quality score: ${Math.round(ref.score?.total || 0)}/100`);
  return issues.length > 0 ? issues.join('; ') : 'No issues detected';
}

function buildCorrections(ref) {
  const fixes = [];
  if (!ref.doi) fixes.push('Search for DOI on doi.org or the publisher website');
  if (!ref.authors || ref.authors.length === 0) fixes.push('Add author names');
  if (!ref.year) fixes.push('Add the publication year');
  if (!ref.journal && !ref.publisher) fixes.push('Add journal name or publisher');
  return fixes.length > 0 ? fixes.join('; ') : 'Reference looks complete';
}

const FALLBACK = {
  name: '', author: '', type: '', year: '', doi: '', journal: '',
  quality: 'N/A', sjr: 'N/A', completeness: 'N/A',
  recency: 'N/A', verification: 'N/A',
  mistakesToCorrect: '', howToCorrect: '',
};

function Edit() {
  const navigate    = useNavigate();
  const location    = useLocation();
  const { id }      = useParams();

  const stored      = getCurrentResult();
  const filenameRef = useRef(location.state?.filename || stored?.filename);
  const resultIdRef = useRef(stored?.id);

  useEffect(() => {
    if (location.state?.filename) filenameRef.current = location.state.filename;
    const s = getCurrentResult();
    if (s?.id) resultIdRef.current = s.id;
  }, [location.state]);

  const rawReference = location.state?.reference;
  const resetKey     = id + '|' + (rawReference?.index ?? rawReference?.id ?? '');

  const buildFormData = () =>
    mapBackendToForm(rawReference) || { ...FALLBACK, id: id || 'new' };

  const [formData, setFormData] = useState(buildFormData);
  const [saved, setSaved]       = useState(false);

  const prevResetKey = useRef(resetKey);
  useEffect(() => {
    if (resetKey !== prevResetKey.current) {
      prevResetKey.current = resetKey;
      setFormData(buildFormData());
      setSaved(false);
    }
  }, [resetKey]);

  const handleInputChange = (e) => {
    const { name, value } = e.target;
    setSaved(false);
    setFormData(prev => ({ ...prev, [name]: value }));
  };

  const handleSave = () => {
    const refId    = parseInt(id) || parseInt(formData.id);
    const resultId = resultIdRef.current;
    if (resultId && refId) {
      updateReference(resultId, refId, formData);
    } else {
      console.warn('handleSave: missing resultId or refId', { resultId, refId });
    }
    setSaved(true);
  };

  const getUpdatedResult = () => {
    const fresh = getCurrentResult();
    return fresh?.result || location.state?.result;
  };

  const handleReturnToList = () => {
    navigate('/reference', {
      state: { result: getUpdatedResult(), filename: filenameRef.current },
    });
  };

  const handleNextReference = () => {
    const result    = getUpdatedResult();
    const currentId = parseInt(id) || parseInt(formData.id);
    const nextId    = currentId + 1;
    const total     = result?.references?.length || 0;

    if (nextId > total) {
      navigate('/reference', {
        state: { result, filename: filenameRef.current },
      });
      return;
    }

    const nextRef = result?.references?.[nextId - 1];
    navigate(`/edit/${nextId}`, {
      state: { reference: nextRef, result, filename: filenameRef.current },
    });
  };

  return (
    <div className="edit-container">
      <div className="edit-page-content">
        <ReferenceForm
          data={formData}
          onInputChange={handleInputChange}
          isEditable={true}
        />

        {saved && (
          <p style={{ color: 'green', textAlign: 'center', margin: '8px 0' }}>
            ✓ Changes saved
          </p>
        )}

        <div className="action-buttons-container">
          <Button variant="secondary" onClick={handleReturnToList}>
            Return to References List
          </Button>
          <Button variant="primary" onClick={handleSave}>
            Save Changes
          </Button>
          <Button variant="primary" onClick={handleNextReference}>
            Next Reference
          </Button>
        </div>
      </div>
    </div>
  );
}

export default Edit;
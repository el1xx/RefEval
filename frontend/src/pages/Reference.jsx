import React from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { Eye, Pencil, ChevronRight, Download } from 'lucide-react';
import './Reference.css';
import { getCurrentResult } from '../services/storage.js';
import Button from '../components/Button.jsx';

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

function Reference() {
  const { state } = useLocation();
  const navigate  = useNavigate();
  const stored   = getCurrentResult();
  const result   = stored?.result   || state?.result;
  const filename = stored?.filename || state?.filename;

  const references = result?.references?.map((ref) => {
    const quality = ref.score?.total || 0;
    let color = 'green';
    if (ref.score?.letter_grade === 'F' || quality < 50) color = 'red';
    else if (
      ref.score?.letter_grade === 'D' ||
      ref.score?.letter_grade === 'C' ||
      quality < 75
    ) color = 'yellow';

    return { id: ref.index, name: ref.title, quality: Math.round(quality), color, fullData: ref };
  }) || [];

  const handleView = (refId) => {
    const reference = references.find(r => r.id === refId);
    navigate(`/view/${refId}`, {
      state: { reference: reference?.fullData || reference, result, filename },
    });
  };

  const handleEdit = (refId) => {
    const reference = references.find(r => r.id === refId);
    navigate(`/edit/${refId}`, {
      state: { reference: reference?.fullData || reference, result, filename },
    });
  };

  return (
    <div className="reference-container">
      <div className="reference-page-content">
        {filename && (
          <div className="reference-header">
            <h2>References from: {filename}</h2>
            <p className="reference-count">Total: {references.length} references</p>
          </div>
        )}

        {result && (
          <div className="reference-summary">
            <div className="summary-stat">
              <span className="stat-label">Average Score:</span>
              <span className="stat-value">{result.average_score}/100</span>
            </div>
            <div className="summary-stat">
              <span className="stat-label">Validated:</span>
              <span className="stat-value">{result.validated_count}</span>
            </div>
            <div className="summary-stat">
              <span className="stat-label">Grades:</span>
              <span className="stat-value">
                A: {result.grade_distribution?.A || 0},{' '}
                B: {result.grade_distribution?.B || 0},{' '}
                C: {result.grade_distribution?.C || 0},{' '}
                D: {result.grade_distribution?.D || 0},{' '}
                F: {result.grade_distribution?.F || 0}
              </span>
            </div>
            <button
              className="download-report-btn"
              onClick={() => downloadJSON(result, filename)}
              aria-label="Download JSON report"
            >
              <Download size={16} />
              Download JSON report
            </button>
          </div>
        )}

        <ul className="reference-list">
          {references.map((ref) => (
            <li
              key={ref.id}
              className={`reference-item bg-${ref.color}`}
              onClick={() => handleView(ref.id)}
            >
              <span className="reference-name">{ref.name}</span>
              <div className="reference-actions">
                <span className="reference-quality">Quality: {ref.quality}/100</span>
                <div className="mobile-chevron"><ChevronRight size={20} /></div>
                <button className="action-btn view-btn"
                  onClick={(e) => { e.stopPropagation(); handleView(ref.id); }}
                  aria-label={`View ${ref.name}`}>
                  <Eye size={20} />
                </button>
                <button className="action-btn edit-btn"
                  onClick={(e) => { e.stopPropagation(); handleEdit(ref.id); }}
                  aria-label={`Edit ${ref.name}`}>
                  <Pencil size={20} />
                </button>
              </div>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

export default Reference;
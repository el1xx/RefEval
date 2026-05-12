import React from 'react';
import './ReferenceForm.css';

const EDITABLE = new Set(['name', 'author', 'type', 'year', 'journal', 'doi']);

const FIELDS = [
  { label: 'Title',               name: 'name' },
  { label: 'Author',              name: 'author' },
  { label: 'Type',                name: 'type' },
  { label: 'Year',                name: 'year' },
  { label: 'Journal / Publisher', name: 'journal' },
  { label: 'DOI',                 name: 'doi' },
  { label: 'Overall Quality',     name: 'quality' },
  { label: 'SJR Ranking',         name: 'sjr' },
  { label: 'Completeness',        name: 'completeness' },
  { label: 'Recency',             name: 'recency' },
  { label: 'Verification',        name: 'verification' },
  { label: 'Mistakes to correct', name: 'mistakesToCorrect', textarea: true },
  { label: 'How to correct',      name: 'howToCorrect',      textarea: true },
];

function ReferenceForm({ data, onInputChange, isEditable }) {
  return (
    <div className="reference-form-wrapper">
      <h2 className="form-section-title">Reference details</h2>
      <form className="reference-form" onSubmit={e => e.preventDefault()}>
        {FIELDS.map(field => {
          const canEdit = isEditable && EDITABLE.has(field.name);
          const value   = data[field.name] ?? '';
          if (field.textarea) {
            return (
              <div className="form-field-group" key={field.name}>
                <label htmlFor={field.name} className="form-label">{field.label}</label>
                {canEdit
                  ? <textarea id={field.name} name={field.name} value={value}
                      onChange={onInputChange} rows={3}
                      className="form-input form-textarea" />
                  : <textarea id={field.name} name={field.name} value={value}
                      readOnly rows={3}
                      className="form-input form-textarea read-only" />
                }
              </div>
            );
          }
          return (
            <div className="form-field-group" key={field.name}>
              <label htmlFor={field.name} className="form-label">{field.label}</label>
              {canEdit
                ? <input type="text" id={field.name} name={field.name} value={value}
                    onChange={onInputChange} className="form-input" />
                : <input type="text" id={field.name} name={field.name} value={value}
                    readOnly className="form-input read-only" />
              }
            </div>
          );
        })}
      </form>
    </div>
  );
}

export default ReferenceForm;
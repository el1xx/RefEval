import React from 'react';
import { useLocation, useNavigate, useParams } from 'react-router-dom';
import Button from '../components/Button.jsx';
import ReferenceForm from '../components/ReferenceForm.jsx';
import { mapBackendToForm } from '../utils/referenceMapper.js';
import { getCurrentResult } from '../services/storage.js';
import './View.css';

function View() {
  const navigate = useNavigate();
  const location = useLocation();
  const { id } = useParams();

  const rawReference = location.state?.reference;
  const stored = getCurrentResult();

  const result = location.state?.result || stored?.result;
  const filename = location.state?.filename || stored?.filename;

  const formData = mapBackendToForm(rawReference) || {
    id: parseInt(id) || 1,
    name: 'Reference name',
    author: 'Author name',
    type: 'Book',
    year: '2023',
    doi: '10.1007/978-3-319-11303-1',
    quality: '51/100',
    mistakesToCorrect: 'Title capitalization, missing page numbers',
    howToCorrect: 'Update title to sentence case, find and add page range.',
  };

  const handleReturnToList = () => {
    navigate('/reference', { state: { result, filename } });
  };

  const handleNextReference = () => {
    const currentId = parseInt(id || formData.id);
    const nextId = currentId + 1;
    const totalRefs = result?.references?.length || 0;

    if (nextId > totalRefs) {
      navigate('/reference', { state: { result, filename } });
      return;
    }

    const nextRef = result?.references?.[nextId - 1];
    navigate(`/view/${nextId}`, {
      state: { reference: nextRef, result, filename },
    });
  };

  const handleEdit = () => {
    navigate(`/edit/${formData.id}`, {
      state: { reference: rawReference || formData, result, filename },
    });
  };

  return (
    <div className="view-container">
      <div className="view-page-content">
        <h1 className="page-title">View Reference</h1>
        <ReferenceForm data={formData} isEditable={false} />
        <div className="action-buttons-container">
          <Button className="button-secondary return-btn" onClick={handleReturnToList}>
            Return to References List
          </Button>
          <Button className="button-primary edit-reference-btn" onClick={handleEdit}>
            Edit Reference
          </Button>
          <Button className="button-primary next-btn" onClick={handleNextReference}>
            Next Reference
          </Button>
        </div>
      </div>
    </div>
  );
}

export default View;
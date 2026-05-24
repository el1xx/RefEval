import React from 'react'
import { useNavigate } from 'react-router-dom'
import { getAllResults, setCurrentResult } from '../services/storage.js'
import './Results.css'

function Results() {
  const navigate = useNavigate()
  const results = getAllResults()

  const handleSelect = (entry) => {
    setCurrentResult(entry.id)
    navigate('/reference', { state: { result: entry.result, filename: entry.filename } })
  }

  if (results.length === 0) {
    return (
      <div className="results-container">
        <h2>No evaluations yet</h2>
        <button className="back-btn" onClick={() => navigate('/')}>
          Upload a PDF
        </button>
      </div>
    )
  }

  return (
    <div className="results-container">
      <h2>Evaluations</h2>
      <p className="results-subtitle">Select a PDF to view its references</p>
      <ul className="results-list">
        {results.map((entry) => (
          <li
            key={entry.id}
            className="results-item"
            onClick={() => handleSelect(entry)}
          >
            <div className="results-item-name">{entry.filename}</div>
            <div className="results-item-meta">
              <span>{entry.result.total_references} references</span>
              <span>Avg score: {entry.result.average_score}/100</span>
              <span>{new Date(entry.timestamp).toLocaleString('sk-SK', {
                      day: '2-digit',
                      month: '2-digit', 
                      year: 'numeric',
                      hour: '2-digit',
                      minute: '2-digit',
                      hour12: false
                    })}
              </span>
            </div>
          </li>
        ))}
      </ul>
      <button className="back-btn" onClick={() => navigate('/')}>
        Upload more PDFs
      </button>
    </div>
  )
}

export default Results
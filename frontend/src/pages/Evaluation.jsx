import { useLocation, useNavigate } from 'react-router-dom'
import { useState } from 'react'
import Button from '../components/Button.jsx'
import { uploadPDF } from '../services/api.js'
import './Evaluation.css'

function Evaluation() {
  const { state } = useLocation()
  const navigate = useNavigate()
  const files = state?.files || []

  const [email, setEmail] = useState('')
  const [validate, setValidate] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [error, setError] = useState(null)

  const startEvaluation = async () => {
    if (files.length === 0) { setError('No files to process'); return }
    if (validate && !email) { setError('Email required for validation'); return }

    setUploading(true)
    setError(null)

    try {
      const file = files[0]
      const response = await uploadPDF(file, { email, validate })
      navigate('/process', {
        state: { jobId: response.job_id, filename: file.name, totalFiles: files.length }
      })
    } catch (err) {
      setError(err.message)
    } finally {
      setUploading(false)
    }
  }

  return (
    <div className="evaluation-container">
      <div className="evaluation-page">
        <h2>Files for Evaluation</h2>

        {files.length === 0 ? (
          <p className="no-files-message">No files received. Please go back and upload files.</p>
        ) : (
          <>
            <ul className="file-list">
              {files.map((file, index) => (
                <li key={index} className="file-item">
                  <div className="file-item-content">
                    <span className="file-name">{file.name}</span>
                    <span className="file-size">{(file.size / 1024).toFixed(2)} KB</span>
                  </div>
                </li>
              ))}
            </ul>

            <div className="evaluation-options">
              <label className="checkbox-label">
                <input
                  type="checkbox"
                  checked={validate}
                  onChange={(e) => setValidate(e.target.checked)}
                  disabled={uploading}
                />
                <span>Validate references (slower, more accurate)</span>
              </label>

              {validate && (
                <div className="email-input-group">
                  <label htmlFor="email">Email:</label>
                  <input
                    id="email"
                    type="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="your@email.com"
                    disabled={uploading}
                  />
                </div>
              )}
            </div>

            {error && <div className="error-message">{error}</div>}
          </>
        )}
      </div>

      <div className='btn-container'>
        <Button onClick={startEvaluation} disabled={uploading || files.length === 0}>
          {uploading ? 'Starting...' : 'Start evaluation'}
        </Button>
      </div>
    </div>
  )
}

export default Evaluation
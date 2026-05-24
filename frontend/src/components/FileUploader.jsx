import React, { useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { uploadPDF, pollJobUntilComplete } from '../services/api.js'
import { saveResult } from '../services/storage.js'
import './FileUploader.css'

function FileUploader() {
  const fileInputRef = useRef(null)
  const [files, setFiles] = useState([])
  const [email, setEmail] = useState('')
  const [validate, setValidate] = useState(false)
  const [status, setStatus] = useState('idle')
  const [currentFile, setCurrentFile] = useState(0)
  const [progress, setProgress] = useState(0)
  const [progressMessage, setProgressMessage] = useState('')
  const [error, setError] = useState(null)
  const [showAllFiles, setShowAllFiles] = useState(false)
  const navigate = useNavigate()

  const handleFileChange = (event) => {
    const selected = Array.from(event.target.files).filter(f => f.name.endsWith('.pdf'))
    setFiles(selected)
  }

  const handleDrop = (event) => {
    event.preventDefault()
    const dropped = Array.from(event.dataTransfer.files).filter(f => f.name.endsWith('.pdf'))
    setFiles(dropped)
  }

  const handleSubmit = async () => {
    if (files.length === 0) return
    if (validate && !email) {
      setError('Please enter an email address to enable validation.')
      return
    }

    setStatus('processing')
    setError(null)

    try {
      for (let i = 0; i < files.length; i++) {
        setCurrentFile(i)
        setProgress(0)
        setProgressMessage(`Processing ${files[i].name}...`)

        const { job_id } = await uploadPDF(files[i], { email, validate })

        const result = await pollJobUntilComplete(job_id, (prog, msg) => {
          setProgress(prog)
          setProgressMessage(msg)
        })
        
        saveResult(result, files[i].name)
      }

      navigate('/results')

    } catch (err) {
      setStatus('error')
      setError(err.message || 'Something went wrong. Please try again.')
    }
  }

  const isLoading = status === 'processing'

  return (
    <div className="uploader-box-wrapper">
      <div
        className="upload-box"
        onDragOver={(e) => e.preventDefault()}
        onDrop={handleDrop}
      >
        <div className="drop-zone">
          {!isLoading ? (
            <>
              <div style={{ 
                display: 'flex', 
                flexDirection: 'column', 
                alignItems: 'center',
                flex: files.length > 0 ? '0 0 auto' : '1',
                justifyContent: 'center'
              }}>
                <button className="select-files-btn" onClick={() => fileInputRef.current.click()}>
                  Select files
                </button>
                <p className="drop-text">Or drop your files here</p>
                <p className="supported-format">Supported format: .pdf</p>
              </div>

              <input ref={fileInputRef} type="file" accept=".pdf" multiple hidden onChange={handleFileChange} />

              {files.length > 0 && (
                <ul className="file-list">
                  {(showAllFiles ? files : files.slice(0, 3)).map((file, index) => (
                    <li key={index} className="file-item">
                      <span className="file-name">{file.name}</span>
                    </li>
                  ))}
                  {files.length > 3 && (
                    <li className="file-item-more" onClick={() => setShowAllFiles(p => !p)}>
                      {showAllFiles ? 'Show less' : `+${files.length - 3} more files...`}
                    </li>
                  )}
                </ul>
              )}

              {files.length > 0 && (
                <div className="validation-options">
                  <label className="validate-label">
                    <input type="checkbox" checked={validate}
                      onChange={(e) => setValidate(e.target.checked)} />
                    Validate references online
                  </label>
                  {validate && (
                    <input type="email" className="email-input"
                      placeholder="Your email (required for validation)"
                      value={email} onChange={(e) => setEmail(e.target.value)} />
                  )}
                </div>
              )}
            </>
          ) : (
            <div className="progress-container">
              <p className="progress-message">
                File {currentFile + 1}/{files.length}: {files[currentFile]?.name}
              </p>
              <p className="progress-message">{progressMessage}</p>
              <div className="progress-bar-track">
                <div
                  className="progress-bar-fill"
                  style={{ width: `${progress}%` }}
                />
              </div>
              <p className="progress-percent">{progress}%</p>
            </div>
          )}
        </div>
      </div>

      {error && <p className="upload-error">{error}</p>}

      <button
        className="submit-btn"
        disabled={files.length === 0 || isLoading}
        onClick={handleSubmit}
      >
        {isLoading ? 'Processing...' : `Submit ${files.length > 1 ? `(${files.length} files)` : ''}`}
      </button>
    </div>
  )
}

export default FileUploader
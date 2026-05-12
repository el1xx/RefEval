const API_BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';

export const uploadPDF = async (file, options = {}) => {
  const formData = new FormData();
  formData.append('file', file);
  formData.append('email', options.email || '');
  formData.append('validate', options.validate || false);

  const response = await fetch(`${API_BASE_URL}/api/upload`, {
    method: 'POST',
    body: formData,
  });

  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || 'Upload failed');
  }
  return await response.json();
};

export const getJobStatus = async (jobId) => {
  const response = await fetch(`${API_BASE_URL}/api/job/${jobId}`);
  if (!response.ok) throw new Error('Failed to get status');
  return await response.json();
};

export const pollJobUntilComplete = async (jobId, onProgress) => {
  return new Promise((resolve, reject) => {
    const poll = async () => {
      try {
        const status = await getJobStatus(jobId);
        onProgress?.(status.progress, status.message);

        if (status.status === 'completed') {
          resolve(status.result);
        } else if (status.status === 'failed') {
          reject(new Error(status.error || 'Job failed'));
        } else {
          setTimeout(poll, 1000);
        }
      } catch (error) {
        reject(error);
      }
    };
    poll();
  });
};

export const checkHealth = async () => {
  const response = await fetch(`${API_BASE_URL}/api/health`);
  return await response.json();
};
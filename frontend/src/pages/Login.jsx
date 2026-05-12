import React, { useState } from 'react';
import { Eye, EyeOff } from 'lucide-react';
import Button from '../components/Button.jsx';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../AuthContext';
import './Login.css';

function Login() {
  const navigate = useNavigate();
  const { login } = useAuth();
  const [formData, setFormData] = useState({ loginId: '', password: '', rememberMe: false });
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  const handleInputChange = (e) => {
    const { name, value, type, checked } = e.target;
    setFormData(prev => ({ ...prev, [name]: type === 'checkbox' ? checked : value }));
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setLoading(true);
    try {
      const success = await login(formData.loginId, formData.password);
      if (success) navigate('/');
      else setError('Login failed. Please check your credentials.');
    } catch {
      setError('An error occurred during login.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="login-container">
      <div className="login-form-card">
        <h2 className="login-title">Welcome Back</h2>
        <p className="login-subtitle">Sign in to continue</p>
        <form className="login-form" onSubmit={handleSubmit}>
          <div className="form-field-group">
            <label htmlFor="loginId" className="form-label">Username or Email</label>
            <input type="text" id="loginId" name="loginId" value={formData.loginId}
              onChange={handleInputChange} placeholder="Enter your username or email"
              className="form-input" required />
          </div>
          <div className="form-field-group">
            <label htmlFor="password" className="form-label">Password</label>
            <div className="password-input-wrapper">
              <input type={showPassword ? 'text' : 'password'} id="password" name="password"
                value={formData.password} onChange={handleInputChange}
                placeholder="Enter your Password" className="form-input" required />
              <span className="toggle-password" onClick={() => setShowPassword(p => !p)}>
                {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
              </span>
            </div>
          </div>
          <div className="form-options">
            <div className="checkbox-wrapper">
              <input type="checkbox" id="rememberMe" name="rememberMe"
                checked={formData.rememberMe} onChange={handleInputChange} />
              <label htmlFor="rememberMe">Remember me</label>
            </div>
            <Link to="/forgot-password" className="forgot-password-link">Forgot Password?</Link>
          </div>
          {error && <p className="error-message">{error}</p>}
          <Button type="submit" variant="primary" disabled={loading}>
            {loading ? 'Logging In...' : 'Login'}
          </Button>
        </form>
        <div className="social-login-container">
          <button className="social-btn google-btn" aria-label="Login with Google">
            <img src="https://upload.wikimedia.org/wikipedia/commons/thumb/3/3c/Google_Favicon_2025.svg/960px-Google_Favicon_2025.svg.png?20251015042304" alt="Google logo" />
          </button>
          <button className="social-btn github-btn" aria-label="Login with GitHub">
            <img src="https://upload.wikimedia.org/wikipedia/commons/9/91/Octicons-mark-github.svg" alt="GitHub logo" />
          </button>
        </div>
        <p className="signup-link-text">
          Don't have an Account? <Link to="/signup" className="signup-link">Sign Up</Link>
        </p>
      </div>
    </div>
  );
}

export default Login;
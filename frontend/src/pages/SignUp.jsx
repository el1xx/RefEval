import React, { useState } from 'react';
import { Eye, EyeOff } from 'lucide-react'; 
import Button from '../components/Button.jsx';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../AuthContext'; 
import './SignUp.css';

function SignUp() {
  const navigate = useNavigate();
  const { signup } = useAuth(); 
  const [formData, setFormData] = useState({
    username: '',
    email: '',
    password: '',
    confirmPassword: '',
    rememberMe: false,
  });
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  const handleInputChange = (e) => {
    const { name, value, type, checked } = e.target;
    setFormData(prevData => ({
      ...prevData,
      [name]: type === 'checkbox' ? checked : value
    }));
  };
  
  const togglePasswordVisibility = (field) => {
    if (field === 'password') {
      setShowPassword(prev => !prev);
    } else if (field === 'confirmPassword') {
      setShowConfirmPassword(prev => !prev);
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setLoading(true);

    if (formData.password !== formData.confirmPassword) {
        setError("Passwords do not match.");
        setLoading(false);
        return;
    }

    try {
      const success = await signup(formData.username, formData.email, formData.password);
      
      if (success) {
        navigate('/'); 
      } else {
        setError('Sign up failed. This email may already be in use.'); 
      }
    } catch (err) {
      setError('An error occurred during sign up.');
    } finally {
      setLoading(false);
    }
  };


  return (
    <div className="signup-container">
      <div className="signup-form-card">
        <h2 className="signup-title">Sign up</h2>
        
        <form className="signup-form" onSubmit={handleSubmit}>
          <div className="form-field-group">
            <label htmlFor="username1" className="form-label">User name</label>
            <input
              type="text"
              id="username1"
              name="username"
              value={formData.username}
              onChange={handleInputChange}
              placeholder="Enter your user name"
              className="form-input"
              required
            />
          </div>
          <div className="form-field-group">
            <label htmlFor="email" className="form-label">Email</label>
            <input
              type="email"
              id="email"
              name="email"
              value={formData.email}
              onChange={handleInputChange}
              placeholder="Enter your email address" 
              className="form-input"
              required
            />
          </div>
          <div className="form-field-group">
            <label htmlFor="password" className="form-label">Password</label>
            <div className="password-input-wrapper">
              <input
                type={showPassword ? 'text' : 'password'}
                id="password"
                name="password"
                value={formData.password}
                onChange={handleInputChange}
                placeholder="Enter your Password"
                className="form-input"
                required
              />
              <span 
                className="toggle-password" 
                onClick={() => togglePasswordVisibility('password')}
              >
                {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
              </span>
            </div>
          </div>
          
          <div className="form-field-group">
            <label htmlFor="confirmPassword" className="form-label">Confirm Password</label>
            <div className="password-input-wrapper">
              <input
                type={showConfirmPassword ? 'text' : 'password'}
                id="confirmPassword"
                name="confirmPassword"
                value={formData.confirmPassword}
                onChange={handleInputChange}
                placeholder="Confirm your Password"
                className="form-input"
                required
              />
              <span 
                className="toggle-password" 
                onClick={() => togglePasswordVisibility('confirmPassword')}
              >
                {showConfirmPassword ? <EyeOff size={18} /> : <Eye size={18} />}
              </span>
            </div>
          </div>
          <div className="form-options">
            <div className="checkbox-wrapper">
              <input
                type="checkbox"
                id="rememberMe"
                name="rememberMe"
                checked={formData.rememberMe}
                onChange={handleInputChange}
              />
              <label htmlFor="rememberMe">Remember me</label>
            </div>
            <Link to="/forgot-password" className="forgot-password-link">
              Forgot Password?
            </Link>
          </div>
          
          {error && <p className="error-message">{error}</p>}

          <Button 
            type="submit" 
            className="button-primary signup-btn-main"
            disabled={loading}
          >
            {loading ? 'Signing Up...' : 'Sign Up'}
          </Button>
        </form>
        
        <div className="social-login-container">
          <button className="social-btn google-btn" aria-label="Sign up with Google">
            <img src="https://upload.wikimedia.org/wikipedia/commons/thumb/3/3c/Google_Favicon_2025.svg/960px-Google_Favicon_2025.svg.png?20251015042304" alt="Google logo" />
          </button>
          <button className="social-btn github-btn" aria-label="Sign up with GitHub">
            <img src="https://upload.wikimedia.org/wikipedia/commons/9/91/Octicons-mark-github.svg" alt="GitHub logo" />
          </button>
        </div>
        
        <p className="login-link-text">
          Already have an Account? <Link to="/login" className="login-link">Login</Link>
        </p>

      </div>
    </div>
  );
}

export default SignUp;
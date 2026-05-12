import React from 'react';
import './Button.css';

const Button = ({ 
  children, 
  variant = 'primary', 
  onClick, 
  disabled = false,
  type = 'button',
  className = ''
}) => {
  const buttonClass = `button-component ${variant === 'secondary' ? 'button-secondary' : 'button-primary'} ${disabled ? 'button-disabled' : ''} ${className}`;

  return (
    <button 
      type={type}
      className={buttonClass}
      onClick={onClick}
      disabled={disabled}
    >
      <span className="button-text">{children}</span>
    </button>
  );
};

export default Button;
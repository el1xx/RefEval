import React from "react";
import { Menu, Github } from "lucide-react";
import logo from '../assets/logo.png';
import "./Footer.css";

function Footer() {
  return (
    <footer className="app-footer">
      <div className="footer-content">
        <div className="footer-logo">
          <img src ={logo} alt="App Logo" className="logo-image" />
        </div>
        <div className="social-links">
          <a href="#" aria-label="GitHub">
            <Github size={24} />
          </a>
        </div>
      </div>
    </footer>
  );
}

export default Footer;

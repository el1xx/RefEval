import React, { useState } from 'react';
import { Menu } from 'lucide-react';
import { Link } from 'react-router-dom';
import SideDrawer from './SideDrawer.jsx';
import logo from '../assets/logo.png';
import './Navbar.css';

function Navbar() {
  const [isDrawerOpen, setIsDrawerOpen] = useState(false);
  const toggleDrawer = () => setIsDrawerOpen(!isDrawerOpen);

  return (
    <header className="navbar">
      <Link to="/" className="logo-link">
        <div className="logo">
          <img src={logo} alt="App Logo" className="logo-image" />
        </div>
      </Link>

      <div className="navigation">
        <nav className="nav-links">
          <Link to="/">Home</Link>
          <Link to="/features" className="nav-link-disabled" tabIndex={-1}>Features</Link>
          <Link to="/aboutus" className="nav-link-disabled" tabIndex={-1}>About us</Link>
          <Link to="/contact" className="nav-link-disabled" tabIndex={-1}>Contact</Link>
        </nav>

        <div className="menu-icon" onClick={toggleDrawer}>
          <Menu size={32} />
        </div>
      </div>

      <SideDrawer
        isOpen={isDrawerOpen}
        onClose={toggleDrawer}
        navLinks={
          <>
            <Link to="/" onClick={toggleDrawer}>Home</Link>
            <Link to="/features" onClick={toggleDrawer}>Features</Link>
            <Link to="/aboutus" onClick={toggleDrawer}>About us</Link>
            <Link to="/contact" onClick={toggleDrawer}>Contact</Link>
          </>
        }
      />
    </header>
  );
}

export default Navbar;
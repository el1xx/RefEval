import React from 'react';
import { X } from 'lucide-react';
import './SideDrawer.css';

function SideDrawer({ isOpen, onClose, navLinks }) {
  const drawerClass = `side-drawer ${isOpen ? 'open' : ''}`;

  return (
    <>
      {isOpen && <div className="backdrop" onClick={onClose} />}

      <div className={drawerClass}>
        <div className="drawer-header">
          <button className="close-btn" onClick={onClose}>
            <X size={24} />
          </button>
        </div>
        <nav className="drawer-nav-links">
          {navLinks}
        </nav>
      </div>
    </>
  );
}

export default SideDrawer;
import React from 'react'
import { Routes, Route } from 'react-router-dom'
import Navbar from './components/Navbar.jsx'
import Footer from './components/Footer.jsx'
import Home from './pages/Home.jsx'
import Evaluation from './pages/Evaluation.jsx'
import Process from './pages/Process.jsx'
import Reference from './pages/Reference.jsx'
import Edit from './pages/Edit.jsx'
import View from './pages/View.jsx'
import Results from './pages/Results.jsx'
import './App.css'

function App() {
  return (
    <div className="app-container">
      <Navbar />
      <main className="content">
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/evaluation" element={<Evaluation />} />
          <Route path="/process" element={<Process />} />
          <Route path="/reference" element={<Reference />} />
          <Route path="/results" element={<Results />} />
          <Route path="/edit/:id" element={<Edit />} />
          <Route path="/view/:id" element={<View />} />
        </Routes>
      </main>
      <Footer />
    </div>
  )
}

export default App
import React, { useState } from 'react';
import FileUploader from '../components/FileUploader';
import Button from '../components/Button';
import './Home.css';


const Home = () => {
  const [selectedFile, setSelectedFile] = useState(null);

  const handleFileSelect = (file) => {
    setSelectedFile(file);
  };

  return (
    <main className="home">
      <div className="content-wrapper">
        <FileUploader onFileSelect={handleFileSelect} />
      </div>
    </main>
  );
};

export default Home;
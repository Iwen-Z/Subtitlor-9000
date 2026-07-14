import { createRoot } from 'react-dom/client';
import { Workbench } from './pages/Workbench.jsx';
import { ProjectPage } from './pages/ProjectPage.jsx';
import './styles.css';

function App() {
  const pathname = window.location.pathname;
  if (pathname.startsWith('/projects/')) {
    return <ProjectPage videoId={decodeURIComponent(pathname.split('/').pop() || '')} />;
  }
  return <Workbench />;
}

createRoot(document.getElementById('root')).render(<App />);

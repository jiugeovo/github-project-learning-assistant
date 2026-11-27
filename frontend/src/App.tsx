import { useEffect, useState } from 'react';
import { ReviewWorkspace } from './features/review/ReviewWorkspace';
import { LearningWorkspace } from './features/learning/LearningWorkspace';
import { ModelConfigurationProvider } from './modelConfiguration';
import { announceWorkbenchReady, inEditor } from './workbenchHost';
import './workbench.css';
import './unified-workbench.css';
import './editor-workbench.css';

export default function App() {
  const [hash, setHash] = useState(location.hash);
  useEffect(() => {
    const update = () => setHash(location.hash);
    window.addEventListener('hashchange', update);
    announceWorkbenchReady();
    return () => window.removeEventListener('hashchange', update);
  }, []);
  const workspace = hash.startsWith('#review') ? <ReviewWorkspace key={hash}/> : <LearningWorkspace/>;
  return <ModelConfigurationProvider>
    {inEditor ? <div className="editor-workbench">{workspace}</div> : workspace}
  </ModelConfigurationProvider>;
}

import { useEffect, useRef } from 'react';
import type { ReviewQuestion } from '../../types';
import { ReviewWorkspace } from '../review/ReviewWorkspace';
import type { ProjectReview } from '../review/types';

export function ProjectReviewDialog({project, onClose, onAsk}: {
  project: ProjectReview; onClose: () => void; onAsk: (question: ReviewQuestion) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (dialog.current && !dialog.current.open) dialog.current.showModal();
  }, []);
  function ask(question: ReviewQuestion) {
    dialog.current?.close();
    onAsk(question);
  }
  return <dialog ref={dialog} className="project-review-dialog" aria-label="当前项目审阅" onClose={event => {
    if (event.target === event.currentTarget) onClose();
  }}>
    <ReviewWorkspace project={project} onClose={() => dialog.current?.close()} onAsk={ask}/>
  </dialog>;
}

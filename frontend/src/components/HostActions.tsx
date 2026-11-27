import type { AnchorHTMLAttributes } from 'react';
import { FileCode2 } from 'lucide-react';
import { inEditor, openSnapshotInEditor, saveInEditor } from '../workbenchHost';

export function ExportLink({path, filename, ...props}: AnchorHTMLAttributes<HTMLAnchorElement> & {
  path: string; filename: string;
}) {
  return <a {...props} href={inEditor ? '#' : '/api' + path} download={inEditor ? undefined : true}
    onClick={event => {
      if (!inEditor) return;
      event.preventDefault();
      void saveInEditor(path, filename).catch(() => {});
    }}/>;
}

export function EditorSourceButton({path, line}: {path: string; line: number}) {
  if (!inEditor) return null;
  return <button type="button" className="text-button" onClick={() => {
    void openSnapshotInEditor(path, line).catch(() => {});
  }}><FileCode2 size={14}/>在编辑器打开快照</button>;
}

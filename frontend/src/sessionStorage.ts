import { editorPreference, inEditor, saveEditorPreference } from './workbenchHost';

export const bytesLabel = (size: number) =>
  size < 1024 ? `${size} B` : size < 1024 * 1024 ? `${(size / 1024).toFixed(1)} KiB` : `${(size / 1024 / 1024).toFixed(1)} MiB`;
export const readStored = (key: string) => {
  if (inEditor) return editorPreference(key);
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
};
export const store = (key: string, value: string | null) => {
  if (inEditor) {
    saveEditorPreference(key, value);
    return;
  }
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch {
    /* Session remains usable without storage. */
  }
};

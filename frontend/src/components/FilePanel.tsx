import type { Dispatch, RefObject, SetStateAction } from 'react';
import { ArrowRight, Check, FileCode2, FileText, Search, X } from 'lucide-react';
import type { Citation, RepoFile, RepoPreview, SessionDetail } from '../types';
import { bytesLabel } from '../sessionStorage';
import { MAX_FILE_BYTES } from '../limits';
import { inEditor } from '../workbenchHost';
export function FilePanel({ session, repo, busy, recommend, fileSearchInput, filter, setFilter, setVisibleFiles, tree, fileScope, setFileScope, loadedPaths, visibleFiles, selected, setSelected, totalCount, totalBytes, readFiles, selectedFiles, limitExceeded, openSource }: { session: SessionDetail | null; repo: RepoPreview; busy: boolean; recommend: () => void; fileSearchInput: RefObject<HTMLInputElement | null>; filter: string; setFilter: Dispatch<SetStateAction<string>>; setVisibleFiles: Dispatch<SetStateAction<number>>; tree: RepoFile[]; fileScope: 'all' | 'loaded' | 'recommended'; setFileScope: Dispatch<SetStateAction<'all' | 'loaded' | 'recommended'>>; loadedPaths: Set<string>; visibleFiles: number; selected: string[]; setSelected: Dispatch<SetStateAction<string[]>>; totalCount: number; totalBytes: number; readFiles: (allFiles?: boolean) => void; selectedFiles: RepoFile[]; limitExceeded: boolean; openSource: (citation: Citation) => void; }) {
  const readableCount = repo.tree.filter(file => file.supported && file.size <= MAX_FILE_BYTES).length;
  const imported = repo.import_summary;
  return (
    <section
      id="files-panel"
      role="tabpanel"
      aria-labelledby="files-tab"
      className="files-panel"
    >
      {(!inEditor || repo.source !== 'local') && <div className="section-description">
        {!inEditor && <p>
          {repo.source === 'local' ? '以下是载入时的本地 Git 提交。' : session
            ? "整仓读取会补全当前固定版本，已有问答和笔记保留。"
            : "默认读取整个仓库的源码、文档和配置，问答时按需检索。"}
        </p>}
        {repo.source !== 'local' && <button
          className="text-button"
          onClick={recommend}
          disabled={busy}
        >
          恢复推荐
        </button>}
      </div>}
      <div className="file-search">
        <Search size={15} />
        <input
          ref={fileSearchInput}
          aria-label="筛选文件路径"
          placeholder="筛选文件路径…"
          value={filter}
          onChange={(event) => {
            setFilter(event.target.value);
            setVisibleFiles(120);
          }}
        />
        <span>{tree.length}</span>
        {filter && <button type="button" className="file-filter-clear" aria-label="清除文件筛选" onClick={() => { setFilter(""); fileSearchInput.current?.focus(); }}><X size={14} /></button>}
      </div>
      <div className="file-scopes" role="group" aria-label="文件范围">
        {([
          { id: "all", label: "全部", count: repo.tree.length },
          { id: "loaded", label: "已读取", count: loadedPaths.size },
          { id: "recommended", label: "推荐", count: repo.recommended_paths.length },
        ] as const).map((scope) => <button type="button" key={scope.id} aria-pressed={fileScope === scope.id}
          onClick={() => { setFileScope(scope.id); setVisibleFiles(120); }}>
          {scope.label}<span>{scope.count}</span>
        </button>)}
      </div>
      <div className="file-list">
        {tree.slice(0, visibleFiles).map((file) => {
          const loaded = loadedPaths.has(file.path);
          const disabled =
            busy || loaded || !file.supported || file.size > MAX_FILE_BYTES;
          return (
            <div
              key={file.path}
              className={`file-row ${loaded ? "loaded" : ""} ${!file.supported || file.size > MAX_FILE_BYTES ? "unsupported" : ""}`}
              title={file.reason ? `${file.path}\n${file.reason}` : file.path}
              onClick={event => {
                if (disabled || (event.target as HTMLElement).closest('input,button')) return;
                setSelected(previous => previous.includes(file.path) ? previous.filter(path => path !== file.path) : [...previous, file.path]);
              }}
            >
              <input
                type="checkbox"
                aria-label={file.path}
                checked={loaded || selected.includes(file.path)}
                disabled={disabled}
                onChange={(event) =>
                  setSelected((previous) =>
                    event.target.checked
                      ? [...previous, file.path]
                      : previous.filter(
                        (path) => path !== file.path,
                      ),
                  )
                }
              />
              <span className="file-checkbox">
                <Check size={11} />
              </span>
              {file.path.endsWith(".py") ? (
                <FileCode2 size={16} />
              ) : (
                <FileText size={16} />
              )}
              <span className="file-name">
                <span className="file-basename">{file.path.split("/").pop()}</span>
                <small className="file-directory">{file.path.includes("/") ? file.path.slice(0, file.path.lastIndexOf("/")) : "根目录"}</small>
              </span>
              <span className={`file-state ${loaded ? "is-loaded" : ""}`}>
                {loaded ? "已读取" : file.size > MAX_FILE_BYTES ? "超限" : !file.supported ? "不支持" : file.recommended ? "推荐" : bytesLabel(file.size)}
              </span>
              {loaded && <button type="button" className="read-file" aria-label={`阅读 ${file.path}`} onClick={() => openSource({ path: file.path, start_line: 1, end_line: 1, url: "" })}>阅读</button>}
            </div>
          );
        })}
        {!tree.length && (
          <div className="inline-empty file-empty"><Search size={20} /><p>没有匹配的文件</p><button type="button" className="text-button" onClick={() => { setFilter(""); setFileScope("all"); fileSearchInput.current?.focus(); }}>清除筛选</button></div>
        )}
        {tree.length > visibleFiles && (
          <button
            className="show-more"
            onClick={() => setVisibleFiles((value) => value + 120)}
          >
            继续显示文件（剩余 {tree.length - visibleFiles}）
          </button>
        )}
      </div>
      <div className="file-selection-footer">
        <div className={limitExceeded ? "limit-exceeded" : ""}>
          <strong>{loadedPaths.size.toLocaleString()} 个已读取 · {readableCount.toLocaleString()} 个可读</strong>
          <span>{imported ? bytesLabel(imported.loaded_bytes) : `选读 ${totalCount.toLocaleString()} 个 · ${bytesLabel(totalBytes)}`}</span>
          <div className="selection-meter" aria-hidden="true"><span style={{ width: `${readableCount ? Math.min(loadedPaths.size / readableCount * 100, 100) : 0}%` }} /></div>
        </div>
        <button
          className="primary-button"
          onClick={() => readFiles()}
          disabled={busy || !!imported}
        >
          {imported ? "整仓已读取" : "读取整个仓库"}
          <ArrowRight size={16} />
        </button>
      </div>
      <div className="repository-read-info">
        {!inEditor && <p>{repo.source === 'local' ? '保存当前提交中的可读文本，跳过本地敏感配置及超出读取预算的文件。' :
          '读取当前固定版本的可读文本，跳过图片、构建目录、子模块及超过 4 MiB 的文件。'}</p>}
        {!imported && <button type="button" className="text-button" onClick={() => readFiles(false)} disabled={busy || !selectedFiles.length || limitExceeded}>只读取所选文件（{selectedFiles.length}）</button>}
        {!!imported?.skipped.length && <details><summary>已跳过 {(imported.skipped_count ?? imported.skipped.length).toLocaleString()} 个文件，查看原因</summary>
          <ul>{imported.skipped.slice(0, 50).map(item => <li key={item.path}><code>{item.path}</code>：{item.reason}</li>)}</ul>
          {imported.skipped.length > 50 && <p>显示前 50 条跳过记录。</p>}
        </details>}
      </div>
      {limitExceeded && (
        <p className="field-error" role="alert">
          所选文件超过 100,000 个或 256 MiB，请减少选读范围；也可整仓读取支持的文本。
        </p>
      )}
    </section>
  );
}

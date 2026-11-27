"""Answer a project follow-up from the frozen source behind its review finding."""
import asyncio

from .conversation import MAX_NEW_CHUNKS
from .retrieval import select_chunks
from .review_source import snapshot_sources


async def answer_about_finding(engine, reviews, repo, sid, reference, question, history):
    rid, fid = reference['review_id'], reference['finding_id']
    snapshot_id, finding = reviews.project_finding(sid, rid, fid)
    snapshot = await asyncio.to_thread(reviews.snapshot, snapshot_id)
    evidence = [finding['location'], *finding['evidence']]
    paths = {location['path'] for location in evidence}
    sources = snapshot_sources(snapshot, paths)
    aliases = {f"{'before' if side == 'old' else 'after'}/{path}": (side, path) for side, path in sources}
    files = [{'path': alias, 'content': sources[key]} for alias, key in aliases.items()]
    original = {key: alias for alias, key in aliases.items()}
    anchors = [{'path': original[location['side'], location['path']],
                'start_line': location['start_line'], 'end_line': location['end_line']}
               for location in evidence if (location['side'], location['path']) in original]

    def retrieve(query, recent):
        return anchors + select_chunks(files, query, recent), {'backend': 'legacy'}

    review_context = ("路径前缀 before/ 表示改动前，after/ 表示改动后。请用本次审阅快照核对这条意见。"
                      f"当前追问的审阅意见是「{finding['title']}」。触发条件：{finding['trigger']}。影响：{finding['impact']}。")
    answer = await engine.answer({**repo, 'source': 'local', 'commit': snapshot['fingerprint']},
                                 files, question, [*history, {'role': 'assistant', 'content': review_context}],
                                 retriever=retrieve, require_sources=True)
    for citation in answer['citations']:
        if int(citation['id'][1:]) > MAX_NEW_CHUNKS:
            continue  # A reused citation already points to its original snapshot.
        side, path = aliases[citation['path']]
        citation.update(path=path, url='', review_id=rid, finding_id=fid, side=side)
    answer['generation'] = {**(answer.get('generation') or {}),
                            'review': {'review_id': rid, 'finding_id': fid, 'title': finding['title']}}
    return answer

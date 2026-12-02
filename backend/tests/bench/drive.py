"""Benchmark driver: runs the real pipeline against tests/bench/site and dumps results.

Usage (from backend/):
  uv run python tests/bench/serve.py 8777 &      # serve the buggy site (run from tests/bench)
  uv run python tests/bench/drive.py rules http://127.0.0.1:8777
  uv run python tests/bench/drive.py ai    http://127.0.0.1:8777   # uses LLM_* from .env; TP_MODEL overrides the model
Ground truth: tests/bench/GROUND_TRUTH.md
"""
import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="tpbench-"))
use_ai = sys.argv[1] == "ai"
os.environ.update(DATABASE_URL=f"sqlite+aiosqlite:///{tmp/'b.db'}", STORAGE_DIR=str(tmp/"s"),
    ALLOW_PRIVATE_TARGETS="true", INTERNAL_AUTH_SECRET="bench", CRAWL_MAX_PAGES="15",
    EXPLORE_SUBMIT_FORMS="true",  # the benchmark site is ours; submitting its forms is safe
    BROWSER_EXECUTABLE_PATH="/usr/bin/google-chrome")
if not use_ai:
    os.environ.update(LLM_BASE_URL="", LLM_API_KEY="", LLM_MODEL="")
else:  # load the user's own provider settings from backend/.env (dotenv in app.config)
    pass
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from tests.conftest import make_client  # noqa  (re-sets env, so re-apply AI env after)
if use_ai:
    from dotenv import dotenv_values
    v = dotenv_values(HERE.parents[1] / ".env")
    for k in ("LLM_BASE_URL","LLM_API_KEY","LLM_MODEL"): os.environ[k] = v.get(k,"")
    os.environ["LLM_MODEL"] = os.environ.get("TP_MODEL") or os.environ["LLM_MODEL"]
from app.db import Base, engine
from app.main import app, lifespan


async def allp(c,url,**q):
    items=[];off=0
    while True:
        j=(await c.get(url,params={**q,"limit":100,"offset":off})).json()["items"]
        items+=j
        if len(j)<100: return items
        off+=100

def gen_journeys(tests):
    return [t[3] for t in tests if t[3].startswith('Journey')]


async def wait(c, url):
    while True:
        j = (await c.get(url)).json()
        if j["status"] in ("completed","failed","cancelled"): return j
        await asyncio.sleep(0.5)

async def main(base):
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    out = {}
    async with lifespan(app), make_client("bench") as c:
        pid = (await c.post("/api/projects", json={"name":"bench","base_url":base+"/","authorized":True})).json()["id"]
        t=time.time(); e=(await c.post(f"/api/projects/{pid}/explorations")).json()
        ex = await wait(c, f"/api/explorations/{e['id']}"); out["explore_s"]=round(time.time()-t,1); out["explore_status"]=ex["status"]
        pages=(await c.get(f"/api/projects/{pid}/pages",params={"limit":100})).json()["items"]
        out["pages"]=[p["url"].removeprefix(base) for p in pages]
        t=time.time(); g=await c.post(f"/api/projects/{pid}/test-cases/generate", json={"use_ai": use_ai})
        out["generate_s"]=round(time.time()-t,1); out["gen"]=g.json()
        tests=await allp(c,f"/api/projects/{pid}/test-cases")
        out["tests"]=[(t_["key"],t_["category"],t_["enabled"],t_["title"]) for t_ in tests]
        # also enable everything incl. disabled real-data submissions, as a user would on staging
        ids=[t_["id"] for t_ in tests]
        t=time.time(); r=(await c.post(f"/api/projects/{pid}/runs", json={"test_case_ids":ids})).json()
        run=await wait(c, f"/api/runs/{r['id']}"); out["run_s"]=round(time.time()-t,1)
        run=(await c.get(f"/api/runs/{run['id']}")).json()
        out["run"]={k:run.get(k) for k in ("status","total","passed","failed","errored","needs_review","error")}
        ex_=await allp(c,f"/api/runs/{run['id']}/executions")
        out["executions"]=[(e_["test_key"],e_["status"],e_["test_title"],(e_.get("error_message") or "")[:160]) for e_ in ex_]
        bugs=(await c.get("/api/bugs",params={"project_id":pid,"limit":100})).json()["items"]
        out["bugs"]=[(b["severity"],b["category"],b["title"],b["affected_url"].removeprefix(base),bool(b.get("ai_analysis")),b["status"]) for b in bugs]
        from tests.bench.manifest import score
        out["score"]=score([{**b,"affected_url":b["affected_url"].removeprefix(base)} for b in bugs if b["status"] in ("open","needs_review")])
        out["journeys"]=gen_journeys(out["tests"])
    (HERE / f"result-{sys.argv[1]}.json").write_text(json.dumps(out,indent=1))
    print(json.dumps({k:v for k,v in out.items() if k not in("tests","executions","bugs")},indent=1))
    print("\nFINDINGS"); [print(" ", b[5], b[0], "|", b[2][:110]) for b in out["bugs"]]
asyncio.run(main(sys.argv[2]))

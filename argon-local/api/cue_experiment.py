import base64, json, subprocess, sys, time, urllib.request, glob, os, tempfile
pdf = sys.argv[1]; mode = sys.argv[2]
CREDIT = {"type":"object","properties":{"name":{"type":"string"},"pro_affiliation":{"type":"string"},"share_percent":{"type":"string"}},"required":["name","pro_affiliation","share_percent"]}
SCHEMA = {"type":"object","properties":{"cues":{"type":"array","items":{"type":"object","properties":{
  "cue_number":{"type":"string"},"title":{"type":"string"},"tc_in":{"type":"string"},"tc_out":{"type":"string"},"duration":{"type":"string"},"usage":{"type":"string"},
  "writers":{"type":"array","items":CREDIT},"publishers":{"type":"array","items":CREDIT}},
  "required":["cue_number","title","tc_in","tc_out","duration","usage","writers","publishers"]}}},"required":["cues"]}
HINT = ("This is a film music cue sheet table. Columns: CUE # | TITLE | COMPOSER / % / SOCIETY | PUBLISHER / % / SOCIETY | PERFORMED BY | MASTER OWNER | START TC | END TC | DURATION | USAGE. "
        "Each cue spans several text lines: the cue number (like 1m01 or 1m02s) may sit on a line above or below its title, and the composers and publishers listed on the lines around the title belong to that cue. "
        "Composer and publisher entries are written 'Name / 50% / GMR'. Copy everything exactly; never invent; empty string if missing. Return every cue in order.")
def ollama(model, prompt, images=None):
    body = {"model":model,"prompt":prompt,"format":SCHEMA,"stream":False,"options":{"temperature":0,"num_ctx":32768}}
    if images: body["images"]=images
    req = urllib.request.Request("http://127.0.0.1:11434/api/generate", data=json.dumps(body).encode(), headers={"content-type":"application/json"})
    return json.loads(json.loads(urllib.request.urlopen(req, timeout=1800).read())["response"])
t=time.time()
if mode == "texto":
    txt = subprocess.run(["podman","run","--rm","-v",f"{pdf}:/c.pdf:z,ro","localhost/argon-deno:2.5.6","pdftotext","-layout","-f","1","-l","1","/c.pdf","-"],capture_output=True,text=True).stdout
    out = ollama("qwen2.5:14b", HINT + "\n\nDOCUMENT:\n" + txt)
else:
    d = tempfile.mkdtemp()
    subprocess.run(["podman","run","--rm","-v",f"{pdf}:/c.pdf:z,ro","-v",f"{d}:/o:z","localhost/argon-deno:2.5.6","pdftoppm","-r","130","-f","1","-l","1","-png","/c.pdf","/o/p"],check=True)
    imgs=[base64.b64encode(open(f,"rb").read()).decode() for f in sorted(glob.glob(d+"/*.png"))]
    out = ollama("qwen2.5vl:7b", HINT, imgs)
cues = out.get("cues",[])
print(f"{mode}: {len(cues)} cues en página 1, {time.time()-t:.0f}s")
for c in cues[:6]:
    print(f"  {c['cue_number']} | {c['title']} | {c['tc_in']}-{c['tc_out']} | {c['usage']} | W: {'; '.join(w['name']+' '+w['share_percent']+' '+w['pro_affiliation'] for w in c['writers'])} | P: {'; '.join(p['name'] for p in c['publishers'])}")

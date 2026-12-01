#!/usr/bin/env python3
"""Private PDF OCR runner. Never prints PDF text, credentials or answer content."""
import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import urllib.request
import urllib.error
import unicodedata
import sys
from quality import preprocess_page, independent_page, compare_fields, parse_v2, self_test as quality_self_test

BOOKS = json.loads(Path(__file__).with_name("books.json").read_text(encoding="utf-8"))
BASE = "https://labzhqsgyothwwxjlapu.supabase.co"
CONFIG = "https://hakimler-yarisiyor.avmuhammedfatihciftci.workers.dev/config.json"
YEAR = re.compile(r"^(19\d{2}|20\d{2})\s+")
EXAM = re.compile(r"KPSS|[Hh][aâ]kim|[Hh]akim|[Yy]arg[ıi]|[Ss][ıi]nav|[Kk]aymakaml[ıi]k|[Ss]ay[ıi][şs]tay|[Rr]aport[öo]r|HMGS|SMMM|M[üu]fetti[şs]",re.I)
NUMBER = re.compile(r"^\s*(\d{1,3})[.)]\s+")
OPTION = re.compile(r"(?<![\w])([A-E])\)\s*")
SOLUTION = re.compile(r"(?m)^\s*Çözüm\s*:",re.I)
ANSWER = re.compile(r"\bCevap\s*[:\-]?\s*([A-E])\s*(?:[’'‘]?\s*(?:dır|dir|dur|dür|tır|tir|tur|tür))?\s*(?:[.\n]|$)",re.I)
INVALID = re.compile(r"(?:soru\s+iptal\s+edil|sorunun\s+doğru\s+cevabı\s+(?:yok|bulunma)|doğru\s+seçenek\s+bulunma|cevap\s+anahtarı\s+hatalı)",re.I)
HEADER = re.compile(r"^(?:\d{1,3}\s+)?M[ÜU]ESS[İI]R\s+ADL[İI].*SORU BANKASI|^[^/]{3,100}Hukuku\s*/\s*[\w\s.]+(?:\s+\d+)?$",re.I)

def clean(s):
    s=unicodedata.normalize("NFC",s)
    s=re.sub(r"(?<=\w)-\s*\n\s*(?=\w)","",s)
    return re.sub(r"[ \t\r]+"," ",s).strip()

def page_lines(text):
    return [x.strip() for x in text.splitlines() if x.strip() and not HEADER.search(x.strip()) and not re.fullmatch(r"\d{1,3}",x.strip())]

def parse_pages(pages, category, topic):
    lines=[]; origins=[]
    for p, text in sorted(pages.items()):
        for line in page_lines(text):
            lines.append(line); origins.append(p)
    candidates=[]
    for i,line in enumerate(lines):
        m=NUMBER.match(line)
        if not m:
            continue
        # Explicit exam header must occur within four preceding lines.
        header=None
        for j in range(i-1,max(-1,i-5),-1):
            if NUMBER.match(lines[j]) or OPTION.search(lines[j]) or SOLUTION.search(lines[j]) or ANSWER.search(lines[j]+"\n"):
                break
            if YEAR.match(lines[j]) and EXAM.search(" ".join(lines[j:i])):
                header=j
                break
        # Include plausible unlabelled question starts in review instead of inventing exam data.
        if header is None:
            look="\n".join(lines[i:min(len(lines),i+28)])
            if not (OPTION.search(look) and SOLUTION.search(look)):
                continue
        candidates.append((i,header,int(m.group(1))))
    accepted=[]; review=[]
    for k,(i,header,num) in enumerate(candidates):
        end=len(lines)
        if k+1<len(candidates):
            ni,nh,_=candidates[k+1]; end=nh if nh is not None else ni
        raw="\n".join(lines[i:end])
        page=origins[i]
        reason=None
        row=None
        if header is None:
            reason="exam_header_missing"
        else:
            exam=clean(" ".join(lines[header:i]))
            year=YEAR.match(exam)
            exam_name=exam[year.end():].strip() if year else ""
            question=NUMBER.sub("",raw,count=1)
            sm=SOLUTION.search(question)
            if not year or not exam_name or not EXAM.search(exam_name):
                reason="exam_header_invalid"
            elif not sm:
                reason="solution_missing"
            else:
                q=question[:sm.start()]
                sol=question[sm.end():]
                matches=list(OPTION.finditer(q))
                answers=list(ANSWER.finditer(sol+"\n"))
                if INVALID.search(sol):
                    reason="cancelled_or_invalid_answer"
                elif [m.group(1) for m in matches]!=list("ABCDE"):
                    reason="options_not_exactly_A_to_E"
                elif len(answers)!=1:
                    reason="answer_missing_or_ambiguous"
                else:
                    stem=clean(q[:matches[0].start()])
                    choices=[clean(q[m.end():matches[j+1].start() if j+1<len(matches) else len(q)]) for j,m in enumerate(matches)]
                    explanation=clean(sol[:answers[0].start()])
                    if len(stem)<15 or len(stem)>10000 or len(explanation)<5 or any(not v or len(v)>6000 for v in choices) or len({v.casefold().strip() for v in choices})!=5:
                        reason="incomplete_or_repeated_text"
                    elif re.search(r"[�©]|ŞU\s*DA\s*SORULABİLİR",stem+"\n"+"\n".join(choices),re.I):
                        reason="ocr_noise_or_extra_question"
                    else:
                        row=dict(number=num,source_page=page,category=category,topic=topic,
                            exam_year=int(year.group(1)),exam_name=exam_name,stem=stem,choices=choices,
                            correct=ord(answers[0].group(1).upper())-65,explanation=explanation)
        if row:
            accepted.append(row)
        else:
            review.append(dict(page=page,number=num,reason=reason,excerpt=raw[:12000]))
    return accepted,review

def request(url,method="GET",data=None,headers=None):
    try:
        req=urllib.request.Request(url,data=data,headers={"User-Agent":"HakimlerYarisiyor-OCR/1.0",**(headers or {})},method=method)
        with urllib.request.urlopen(req,timeout=180) as res:
            return res.read()
    except urllib.error.HTTPError as e:
        # Do not print response bodies or URLs: logs on a public repo are public.
        raise RuntimeError("HTTP "+str(e.code)) from None
    except Exception:
        raise RuntimeError("Network request failed") from None

class API:
    def __init__(self):
        print("Step: load public configuration",flush=True)
        cfg=json.loads(request(CONFIG))
        if cfg.get("url")!=BASE:
            raise RuntimeError("Unexpected project configuration")
        self.key=cfg["publishableKey"]
        self.login()
    def login(self):
        print("Step: authenticate OCR account",flush=True)
        if not os.environ.get("OCR_EMAIL") or not os.environ.get("OCR_PASSWORD"):
            raise RuntimeError("OCR credentials missing")
        payload=dict(email=os.environ["OCR_EMAIL"],password=os.environ["OCR_PASSWORD"])
        res=json.loads(request(BASE+"/auth/v1/token?grant_type=password","POST",json.dumps(payload).encode(),{"apikey":self.key,"Content-Type":"application/json"}))
        self.token=res["access_token"]
    def headers(self):
        return {"apikey":self.key,"Authorization":"Bearer "+self.token,"Content-Type":"application/json"}
    def rpc(self,action,payload):
        data=json.dumps(dict(action=action,payload=payload),ensure_ascii=False).encode()
        try:
            result=request(BASE+"/rest/v1/rpc/ocr_batch","POST",data,self.headers())
        except RuntimeError as e:
            if str(e)!="HTTP 401":
                raise
            self.login()
            result=request(BASE+"/rest/v1/rpc/ocr_batch","POST",data,self.headers())
        return json.loads(result)
    def pdf(self,book):
        filename = "cezaozel-cmk.pdf" if book == "ceza-ozel-cmk" else book + ".pdf"
        return request(BASE+"/storage/v1/object/authenticated/question-pdfs/"+filename,headers=self.headers())

def ocr_page(args):
    pdf,page=args
    native=subprocess.run(["pdftotext","-f",str(page),"-l",str(page),"-layout",pdf,"-"],capture_output=True,timeout=60,check=True).stdout.decode("utf-8",errors="replace")
    if len(native.strip())>=120 and "\ufffd" not in native:
        return page,native
    raster=subprocess.run(["pdftoppm","-f",str(page),"-l",str(page),"-singlefile","-scale-to","2200","-gray","-png",pdf],capture_output=True,timeout=90,check=True).stdout
    result=subprocess.run(["tesseract","stdin","stdout","-l","tur","--psm","6"],input=raster,capture_output=True,timeout=120,check=True,env={**os.environ,"OMP_THREAD_LIMIT":"1"})
    return page,result.stdout.decode("utf-8",errors="replace")

def batches(seq,n):
    for i in range(0,len(seq),n):
        yield seq[i:i+n]

def split_contiguous(pages):
    block={}
    for page,body in sorted(pages.items()):
        if block and page!=max(block)+1:
            yield block
            block={}
        block[page]=body
    if block:
        yield block

def required_pages(book,pilot_pages):
    info=BOOKS[book]
    chapters=info['chapters']
    required=[]
    for i,chapter in enumerate(chapters):
        if chapter[1] is None:
            continue
        end=chapters[i+1][0]-1 if i+1<len(chapters) else info["pages"]
        required.extend(range(chapter[0],end+1))
    if pilot_pages>0:
        if pilot_pages>=12 and len(required)>pilot_pages:
            sizes=[pilot_pages//3,pilot_pages//3,pilot_pages-2*(pilot_pages//3)]
            starts=[0,(len(required)-sizes[1])//2,len(required)-sizes[2]]
            required=sorted({p for start,size in zip(starts,sizes) for p in required[start:start+size]})
        else:
            required=required[:pilot_pages]
    return required



def audit_context(book,pilot_pages):
    targets=set(required_pages(book,pilot_pages))
    allowed=set(required_pages(book,0))
    context={p+d for p in targets for d in range(-2,3) if p+d in allowed}
    return targets,sorted(context)

def audit_run(book,pilot_pages,stage_drafts=False):
    info=BOOKS[book]
    api=API()
    pdf=api.pdf(book)
    if hashlib.sha256(pdf).hexdigest()!=info["sha"]:
        raise RuntimeError("PDF differs from the verified source edition; do not use this chapter map")
    targets,context=audit_context(book,pilot_pages)
    by_version={}
    with tempfile.TemporaryDirectory() as tmp:
        path=str(Path(tmp)/"source.pdf")
        Path(path).write_bytes(pdf)
        del pdf
        for version,reader in [("2",preprocess_page),("3",independent_page)]:
            common=dict(book=book,hash=info["sha"],version=version)
            cached=set(api.rpc("status",common)["pages"])
            missing=[p for p in context if p not in cached]
            print(f"Verification pass {version}: selected={len(context)}, cached={len(context)-len(missing)}",flush=True)
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(3,os.cpu_count() or 2)) as pool:
                group=[]
                for p,body in pool.map(reader,[(path,p) for p in missing]):
                    group.append(dict(page=p,body=body[:60000]))
                    if len(group)==8:
                        api.rpc("put_pages",{**common,"rows":group});group=[]
                if group: api.rpc("put_pages",{**common,"rows":group})
            pages={}
            for start in range(1,info["pages"]+1,20):
                if not any(start<=p<start+20 for p in context): continue
                for row in api.rpc("get_pages",{**common,"start":start}):
                    if row["page"] in context: pages[row["page"]]=row["body"]
            if set(pages)!=set(context): raise RuntimeError("OCR checkpoint is incomplete")
            by_version[version]=pages
    parsed={}
    for version,pages in by_version.items():
        ok={}; review={}
        for i,chapter in enumerate(info["chapters"]):
            first,topic=chapter[:2]
            if topic is None: continue
            last=info["chapters"][i+1][0]-1 if i+1<len(info["chapters"]) else info["pages"]
            category=chapter[2] if len(chapter)>2 else info["category"]
            for block in split_contiguous({p:t for p,t in pages.items() if first<=p<=last}):
                good,bad=parse_v2(block,category,topic)
                for item in good:
                    key=(item["source_page"],item["number"])
                    if key[0] in targets: ok[key]=item
                for item in bad:
                    key=(item["page"],item["number"])
                    if key[0] in targets: review[key]=item
        parsed[version]=(ok,review)
    a,ar=parsed["2"]; b,br=parsed["3"]
    keys=set(a)|set(ar)|set(b)|set(br)
    exact=single=conflict=unresolved=0
    accepted=[]; reviews=[]
    for key in sorted(keys):
        x,y=a.get(key),b.get(key)
        if x and y:
            diff=compare_fields(x,y)
            if not diff:
                exact+=1
                accepted.append({**x,"verification":"two_ocr_passes_agree"})
            else:
                conflict+=1
                reviews.append(dict(page=key[0],number=key[1],reason="two_pass_conflict:"+",".join(diff),excerpt=json.dumps({"pass2":x,"pass3":y},ensure_ascii=False)[:12000]))
        elif x or y:
            single+=1
            item=x or y
            reviews.append(dict(page=key[0],number=key[1],reason="single_pass_only",excerpt=json.dumps(item,ensure_ascii=False)[:12000]))
        else:
            unresolved+=1
            reviews.append(ar.get(key) or br[key])
    common=dict(book=book,hash=info["sha"],version="3")
    staged=skipped=0
    for group in batches(accepted,10):
        api.rpc("candidates_v3",{**common,"rows":group})
        if stage_drafts and pilot_pages==0:
            stats=api.rpc("stage",{**common,"rows":group})
            staged+=stats["saved"]; skipped+=stats["skipped"]
    for group in batches(reviews,10):
        api.rpc("review",{**common,"rows":group})
    print(f"Verification v3: target_pages={len(targets)}; context_pages={len(context)}; primary_complete={len(a)}; independent_complete={len(b)}; union_candidates={len(keys)}; agreement={exact}; single_pass={single}; conflicts={conflict}; unresolved={unresolved}; structurally_complete_union={exact+single+conflict}",flush=True)
    print(f"Verification staging: new_drafts={staged}; skipped={skipped}; publication evaluated by database eligibility policy",flush=True)



def audit_v4(book,pilot_pages,stage_drafts=False,manual_stage=False):
    from reconcile import regional_page,reconcile
    info=BOOKS[book]
    api=API()
    pdf=api.pdf(book)
    if hashlib.sha256(pdf).hexdigest()!=info["sha"]:
        raise RuntimeError("PDF differs from the verified source edition; do not use this chapter map")
    targets,context=audit_context(book,pilot_pages)
    allowed=set(context)
    def read_pass(version,reader,selected,path):
        selected=sorted(set(selected))
        common=dict(book=book,hash=info["sha"],version=version)
        cached=set(api.rpc("status",common)["pages"])
        missing=[p for p in selected if p not in cached]
        print(f"OCR 4 pass {version}: selected={len(selected)}, cached={len(selected)-len(missing)}",flush=True)
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(3,os.cpu_count() or 2)) as pool:
            group=[]
            for p,body in pool.map(reader,[(path,p) for p in missing]):
                group.append(dict(page=p,body=body[:60000]))
                if len(group)==8: api.rpc("put_pages",{**common,"rows":group});group=[]
            if group: api.rpc("put_pages",{**common,"rows":group})
        pages={}
        for start in range(1,info["pages"]+1,20):
            if not any(start<=p<start+20 for p in selected): continue
            for row in api.rpc("get_pages",{**common,"start":start}):
                if row["page"] in selected: pages[row["page"]]=row["body"]
        if set(pages)!=set(selected): raise RuntimeError("OCR checkpoint is incomplete")
        return pages
    def parse_book(pages):
        ok={}; review={}
        for i,chapter in enumerate(info["chapters"]):
            first,topic=chapter[:2]
            if topic is None: continue
            last=info["chapters"][i+1][0]-1 if i+1<len(info["chapters"]) else info["pages"]
            category=chapter[2] if len(chapter)>2 else info["category"]
            for block in split_contiguous({p:t for p,t in pages.items() if first<=p<=last}):
                good,bad=parse_v2(block,category,topic)
                for item in good:
                    key=(item["source_page"],item["number"])
                    if key[0] in targets: ok[key]=item
                for item in bad:
                    key=(item["page"],item["number"])
                    if key[0] in targets and key not in ok: review[key]=item
        return ok,review
    with tempfile.TemporaryDirectory() as tmp:
        path=str(Path(tmp)/"source.pdf")
        Path(path).write_bytes(pdf)
        del pdf
        a,ar=parse_book(read_pass("2",preprocess_page,context,path))
        b,br=parse_book(read_pass("3",independent_page,context,path))
        keys=set(a)|set(ar)|set(b)|set(br)
        problem=set()
        for key in keys:
            rows=[r[key] for r in (a,b) if key in r]
            # In manual mode a complete extraction suffices; re-read only structural gaps.
            if manual_stage:
                if not rows: problem.add(key[0])
            else:
                result,_,_=reconcile(rows)
                if result is None: problem.add(key[0])
        # Recover starts missed by both readings; include nearby solution continuations.
        recognized={k[0] for k in keys}
        problem|={p for p in targets if p not in recognized}
        selected={p+d for p in problem for d in range(-2,4) if p+d in allowed}
        if manual_stage:
            # Reuse every already available regional reading, particularly the completed first book.
            cached4=set(api.rpc("status",dict(book=book,hash=info["sha"],version="4"))["pages"])
            selected|=cached4 & allowed
        c,cr=parse_book(read_pass("4",regional_page,selected,path))
    keys|=set(c)|set(cr)
    accepted=[]; reviews=[]; counts={}; manual_rows=[]
    complete_union=len(set(a)|set(b)|set(c))
    critical=high99=high95=high90=low=0
    for key in sorted(keys):
        rows=[r[key] for r in (a,b,c) if key in r]
        item,reason,score=reconcile(rows)
        if manual_stage and rows:
            # Do not invent missing values or mix unresolved text across readings.
            # Prefer consensus; otherwise retain one structurally complete source reading.
            chosen=dict(item if item is not None else rows[0])
            chosen["verification"]="manual_review_required"
            manual_rows.append(chosen)
        if item is not None:
            accepted.append(item)
        else:
            if not rows:
                candidate=ar.get(key) or br.get(key) or cr.get(key)
                reason=candidate["reason"]
                excerpt=candidate.get("excerpt","")
            else:
                excerpt=json.dumps({"similarity":score,"readings":rows},ensure_ascii=False)[:12000]
            reviews.append(dict(page=key[0],number=key[1],reason=reason,excerpt=excerpt))
        counts[reason]=counts.get(reason,0)+1
    common=dict(book=book,hash=info["sha"],version="4")
    staged=skipped=0
    for group in batches(accepted,10):
        api.rpc("candidates_v4",{**common,"rows":group})
        if stage_drafts and pilot_pages==0 and not manual_stage:
            stats=api.rpc("stage",{**common,"rows":group})
            staged+=stats["saved"];skipped+=stats["skipped"]
    for group in batches(reviews,10): api.rpc("review",{**common,"rows":group})
    if manual_stage and stage_drafts and pilot_pages==0:
        # The existing guarded staging RPC deduplicates and always inserts active=false.
        for group in batches(manual_rows,10):
            stats=api.rpc("stage",{**common,"rows":group})
            staged+=stats["saved"];skipped+=stats["skipped"]
        print(f"Manual review import: complete_drafts_considered={len(manual_rows)}; new_drafts={staged}; skipped_or_duplicate={skipped}; incomplete_candidates={len(keys)-len(manual_rows)}; publication evaluated by database eligibility policy",flush=True)
    print(f"OCR 4 result: pages={len(targets)}; regional_pages={len(selected)}; primary_complete={len(a)}; secondary_complete={len(b)}; regional_complete={len(c)}; union_candidates={len(keys)}; structurally_complete_union={complete_union}; field_consensus={len(accepted)}; review={len(reviews)}; new_drafts={staged}; skipped={skipped}; publication evaluated by database eligibility policy",flush=True)
    # Aggregate counts only, never expose copyrighted text or credentials in public logs.
    safe_counts={k:v for k,v in counts.items() if re.fullmatch(r"[a-z0-9_:,]+",k)}
    print("OCR 4 reason counts: "+json.dumps(safe_counts,sort_keys=True),flush=True)


def check_cache(book,pilot_pages,verify_source=False,quality_v4=False):
    info=BOOKS[book]
    cached=set(API().rpc('status',dict(book=book,hash=info['sha'],version='2'))['pages'])
    required=required_pages(book,pilot_pages)
    if verify_source:
        _,required=audit_context(book,pilot_pages)
        independent=set(API().rpc('status',dict(book=book,hash=info['sha'],version='3'))['pages'])
        cached=cached & independent
    missing=len(set(required)-cached)
    if quality_v4:
        # Third regional pass is selected after parsing, so OCR dependencies are required.
        missing=max(1,missing)
    print(f'Checkpoint: {len(required)-missing}/{len(required)} pages cached',flush=True)
    with open(os.environ['GITHUB_OUTPUT'],'a',encoding='utf-8') as out:
        out.write('needs_ocr='+('true' if missing else 'false')+'\n')


def run(book,pilot_pages,stage_drafts=False):
    info=BOOKS[book]
    api=API()
    print("Step: download private PDF",flush=True)
    pdf=api.pdf(book)
    print("Step: verify source fingerprint",flush=True)
    if hashlib.sha256(pdf).hexdigest()!=info["sha"]:
        raise RuntimeError("PDF differs from the verified source edition; do not use this chapter map")
    common=dict(book=book,hash=info["sha"],version="2")
    chapters=info["chapters"]
    required=required_pages(book,pilot_pages)
    print("Step: read OCR checkpoint",flush=True)
    cached=set(api.rpc("status",common)["pages"])
    missing=[p for p in required if p not in cached]
    print(f"Pages selected: {len(required)}; cached: {len(required)-len(missing)}",flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        path=str(Path(tmp)/"source.pdf")
        Path(path).write_bytes(pdf)
        del pdf
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4,os.cpu_count() or 2)) as pool:
            group=[]
            for p,body in pool.map(preprocess_page,[(path,p) for p in missing]):
                group.append(dict(page=p,body=body[:60000]))
                if len(group)==8:
                    api.rpc("put_pages",{**common,"rows":group})
                    group=[]
            if group:
                api.rpc("put_pages",{**common,"rows":group})
    pages={}
    for start in range(1,info["pages"]+1,20):
        for row in api.rpc("get_pages",{**common,"start":start}):
            if row["page"] in required:
                pages[row["page"]]=row["body"]
    if set(pages)!=set(required):
        raise RuntimeError("OCR checkpoint is incomplete")
    count=skipped=flagged=eligible=old_eligible=0
    baseline={}
    if pilot_pages>0:
        for start in range(1,info["pages"]+1,20):
            if not any(start<=p<start+20 for p in required):
                continue
            for row in api.rpc("get_pages",{**common,"version":"1","start":start}):
                if row["page"] in required:
                    baseline[row["page"]]=row["body"]
    for i,chapter in enumerate(chapters):
        first,topic=chapter[:2]
        if topic is None:
            continue
        last=chapters[i+1][0]-1 if i+1<len(chapters) else info["pages"]
        part={p:t for p,t in pages.items() if first<=p<=last}
        if not part:
            continue
        category=chapter[2] if len(chapter)>2 else info["category"]
        for block in split_contiguous(part):
            ok,review=parse_v2(block,category,topic)
            eligible+=len(ok)
            for group in batches(ok,10):
                api.rpc("candidates_v2",{**common,"rows":group})
                if stage_drafts and not pilot_pages:
                    stats=api.rpc("stage",{**common,"rows":group})
                    count+=stats["saved"]; skipped+=stats["skipped"]
            for group in batches(review,10):
                stats=api.rpc("review",{**common,"rows":group})
                flagged+=stats["saved"]
            if pilot_pages>0:
                for old_block in split_contiguous({p:baseline[p] for p in block if p in baseline}):
                    old,_=parse_pages(old_block,category,topic)
                    old_eligible+=len(old)
    print(f"Quality v2: complete candidates={eligible}; review candidates={flagged}; v1 comparable candidates={old_eligible}; v1 comparable pages={len(baseline)}; pilot={pilot_pages>0}",flush=True)
    print(f"New drafts: {count}; skipped/possible duplicates: {skipped}; review candidates: {flagged}",flush=True)

def self_test():
    sample="2025 KPSS\n1. Örnek soru metni hangisidir?\nA) Bir\nB) İki\nC) Üç\nD) Dört\nE) Beş\nÇözüm: Örnek açıklama burada.\n"
    rows,reviews=parse_pages({9:sample,10:"Cevap C'dir.\n2024 KPSS\n2. İkinci örnek soru metni hangisidir?\nA) A\nB) B\nC) C\nE) E\nÇözüm: Açıklama.\nCevap C'dir."},"Test","Konu")
    assert len(rows)==1 and rows[0]["correct"]==2 and rows[0]["source_page"]==9
    assert len(reviews)==1 and reviews[0]["reason"]=="options_not_exactly_A_to_E"
    print("Parser self-test passed",flush=True)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--book",choices=list(BOOKS))
    parser.add_argument("--pilot-pages",type=int,default=0)
    parser.add_argument("--self-test",action="store_true")
    parser.add_argument("--stage-drafts",action="store_true")
    parser.add_argument("--check-cache",action="store_true")
    parser.add_argument("--verify-source",action="store_true")
    parser.add_argument("--quality-v4",action="store_true")
    parser.add_argument("--manual-stage",action="store_true")
    args=parser.parse_args()
    if args.self_test:
        from reconcile import self_test as consensus_test
        self_test();quality_self_test();consensus_test();return
    if not args.book or not 0<=args.pilot_pages<=600:
        parser.error("Invalid book or pilot page count")
    if args.check_cache:
        check_cache(args.book,args.pilot_pages,args.verify_source,args.quality_v4);return
    if args.quality_v4:
        audit_v4(args.book,args.pilot_pages,args.stage_drafts,args.manual_stage);return
    if args.verify_source:
        audit_run(args.book,args.pilot_pages,args.stage_drafts);return
    run(args.book,args.pilot_pages,args.stage_drafts)

if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        # Restrict output to error type, never traceback or raw source.
        safe_errors={"OCR credentials missing","Network request failed","Unexpected project configuration","PDF differs from the verified source edition; do not use this chapter map","OCR checkpoint is incomplete"}
        detail=str(exc) if isinstance(exc,RuntimeError) and (str(exc) in safe_errors or re.fullmatch(r"HTTP [1-5][0-9]{2}",str(exc))) else type(exc).__name__
        print("OCR failed: "+detail,file=sys.stderr)
        sys.exit(1)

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
from quality import preprocess_page, parse_v2, self_test as quality_self_test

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


def check_cache(book,pilot_pages):
    info=BOOKS[book]
    cached=set(API().rpc('status',dict(book=book,hash=info['sha'],version='2'))['pages'])
    required=required_pages(book,pilot_pages)
    missing=len(set(required)-cached)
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
    args=parser.parse_args()
    if args.self_test:
        self_test();quality_self_test();return
    if not args.book or not 0<=args.pilot_pages<=600:
        parser.error("Invalid book or pilot page count")
    if args.check_cache:
        check_cache(args.book,args.pilot_pages);return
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

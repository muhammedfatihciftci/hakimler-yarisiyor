"""OCR quality pass: remove printed rules, preserve source metadata, validate explicit answers."""
import os
import re
import subprocess
import unicodedata

YEAR = re.compile(r"^[\s|İIl!.'(/,©\u2014–—-]*(?:[0-9]\s+)?1?((?:19|20)\d{2})(?=[\s|,.\-–—A-Za-zÇĞİÖŞÜçğıöşü])")
EXAM = re.compile(r"KPSS|\bSTS\b|Hukuk\s*Denklik|TODA[İIıi]E|h[aâ]k[iı]m|yarg[ıi]|s[ıi]nav|kaymakam|say[ıi][şs]tay|raport[öo]r|HMGS|SMMM|m[üu]fetti[şs]|uzman|denet[çc]i|ALES|YDS|icra m[üu]d[üu]r|or[iı]j[iı]nal soru|uyarlama",re.I)
NUM = re.compile(r"^[\s|]*(\d{1,3})[.,)][.)]?[ \t]+")
OPT = re.compile(r"(?<![\w])(?:(?P<letter>[ABDE]|C[CcO0G]?|[O0]|©|[O0]G)\s*\)|(?P<copyright>©)(?=[ \t]+\S))")
SOL = re.compile(r"(?m)^[ \t|.,:)\-–—]*?(?:[iIlşj]\s+|iş\s+)?[ÇC][öo][z2][üu]m[ \t]*[:;.]",re.I)
ANS = re.compile(r"(?<!\w)Ce(?:[ \t]*-[ \t]*\n[ \t]*)?vap[ \t]*[.,:\-–]?[ \t]*([A-E])(?:[ \t]*[’'‘]?[ \t]*(?:dır|dir|dur|dür|tır|tir|tur|tür))?(?=[ \t]*(?:[.,;!]|$|\n))",re.I|re.M)
INVALID = re.compile(r"soru\s+iptal\s+edil|sorunun\s+doğru\s+cevabı\s+(?:yok|bulunma)|doğru\s+seçenek\s+bulunma|cevap\s+anahtarı\s+hatalı",re.I)
BONUS = re.compile(r"(?im)^\s*(?:ŞU\s*DA\s*SORULAB[İI]L[İI]R|SORU\s+\d+\s*:)")
FOOT = re.compile(r"(?i)^(?:\d{1,3}\s+)?M[ÜU]ESS[İI]R.*SORU BANKASI|^[^/]{3,100}Hukuku\s*/")
def clean(text):
    text=unicodedata.normalize("NFC",text)
    text=re.sub(r"(?m)[ \t]+[|][ \t]*$","",text)
    text=re.sub(r"(?<=\w)-[ \t]*\n[ \t]*(?=\w)","",text)
    return re.sub(r"\s+"," ",text).strip(" |")

def preprocess_page(args):
    import cv2
    import numpy as np
    pdf,page=args
    native=subprocess.run(["pdftotext","-f",str(page),"-l",str(page),"-layout",pdf,"-"],capture_output=True,timeout=60,check=True).stdout.decode("utf-8",errors="replace")
    if len(native.strip())>=120 and "\ufffd" not in native:
        return page,native
    raster=subprocess.run(["pdftoppm","-f",str(page),"-l",str(page),"-singlefile","-scale-to","3200","-gray","-png",pdf],capture_output=True,timeout=90,check=True).stdout
    gray=cv2.imdecode(np.frombuffer(raster,np.uint8),cv2.IMREAD_GRAYSCALE)
    if gray is None:
        raise RuntimeError("Page rendering failed")
    h,w=gray.shape
    # The inspected editions share boxed headers and alternating outer margins.
    # Remove only long contiguous ruled strokes, never an inferred text line.
    gray=gray[int(.078*h):int(.97*h),int(.043*w):int(.957*w)].copy()
    ink=cv2.threshold(gray,175,255,cv2.THRESH_BINARY_INV)[1]
    rules=cv2.morphologyEx(ink,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(max(50,int(w*.13)),1)))
    rules=cv2.dilate(rules,np.ones((3,1),np.uint8))
    gray[rules>0]=255
    ok,buffer=cv2.imencode(".png",gray)
    if not ok:
        raise RuntimeError("Page rendering failed")
    out=subprocess.run(["tesseract","stdin","stdout","-l","tur","--psm","6"],input=buffer.tobytes(),capture_output=True,timeout=150,check=True,env={**os.environ,"OMP_THREAD_LIMIT":"1"})
    return page,out.stdout.decode("utf-8",errors="replace")

def parse_v2(pages,category,topic):
    lines=[]; origins=[]
    for page,body in sorted(pages.items()):
        for line in body.splitlines():
            line=line.strip()
            if not line or FOOT.search(line) or re.fullmatch(r"[\s|—–_.<>=]+|\d{1,3}",line):
                continue
            lines.append(line); origins.append(page)
    # Retain line offsets and physical pages, including questions across pages.
    text="\n".join(lines)+"\n"
    starts=[]; pos=0
    for line in lines:
        starts.append(pos); pos+=len(line)+1
    solutions=list(SOL.finditer(text))
    numbered=[(i,NUM.match(line)) for i,line in enumerate(lines) if NUM.match(line)]
    heads=[]
    for i,line in enumerate(lines):
        m=YEAR.match(line)
        if not m: continue
        for j in range(i+1,min(len(lines),i+9)):
            if SOL.search(lines[j]) or (OPT.search(lines[j]) and not YEAR.match(lines[j])) or ANS.search(lines[j]):
                break
            n=NUM.match(lines[j])
            if n:
                header=clean(line[m.start(1):]+"\n"+"\n".join(lines[i+1:j]))
                if EXAM.search(header):
                    if not any(h[0]==j for h in heads):
                        heads.append((j,i,int(m.group(1)),header))
                break
    candidates=[]
    for k,sm in enumerate(solutions):
        lo=solutions[k-1].end() if k else 0
        previous=list(ANS.finditer(text,lo,sm.start()))
        if previous: lo=previous[-1].end()
        eligible=[h for h in heads if lo<=starts[h[0]]<sm.start()]
        # A known exam header is required; unlabelled starts are review only.
        if eligible:
            j,hi,year,header=eligible[-1]
            if len(eligible)>1:
                # Multiple explicit question starts before one solution are ambiguous.
                candidates.append((sm,j,hi,year,header,"multiple_questions_before_solution"))
            else:
                candidates.append((sm,j,hi,year,header,None))
        else:
            plausible=[i for i,n in numbered if lo<=starts[i]<sm.start() and OPT.search(text[starts[i]:sm.start()])]
            if plausible:
                candidates.append((sm,plausible[0],plausible[0],None,"","exam_header_missing"))
    accepted=[]; reviews=[]
    for k,(sm,j,hi,year,header,reason) in enumerate(candidates):
        end=starts[candidates[k+1][2]] if k+1<len(candidates) else len(text)
        # Never allow a later, unrecognised solution to supply this question's answer.
        next_sol=next((z.start() for z in solutions if z.start()>sm.start()),None)
        if next_sol is not None: end=min(end,next_sol)
        # A subsequent explicitly labelled question may have no solution marker.
        later=[starts[h[1]] for h in heads if starts[h[1]]>sm.start()]
        if later: end=min(end,later[0])
        n=NUM.match(lines[j]); number=int(n.group(1)); page=origins[j]
        if number<1: continue
        raw=text[starts[j]:end]
        body=text[starts[j]+n.end():sm.start()]
        body=re.sub(r"^[ \t]*(?:[o©●•]|[–—])(?:[ \t]+)","",body)
        solution=text[sm.end():end]
        # Only the first explicit answer before any bonus question can be used.
        bonus=BONUS.search(solution)
        if bonus: solution=solution[:bonus.start()]
        answers=list(ANS.finditer(solution))
        options=list(OPT.finditer(body))
        letters=[("C" if (m.group("letter") or m.group("copyright")).upper() in ("C","CC","CO","C0","CG","O","0","©","OG","0G") else m.group("letter").upper()) for m in options]
        if reason is None:
            if INVALID.search(solution): reason="cancelled_or_invalid_answer"
            elif letters!=list("ABCDE"): reason="options_not_exactly_A_to_E"
            elif not answers or len({a.group(1).upper() for a in answers})!=1: reason="answer_missing_or_ambiguous"
            elif BONUS.search(body): reason="ocr_noise_or_extra_question"
            else:
                stem=clean(body[:options[0].start()])
                choices=[clean(body[m.end():options[i+1].start() if i+1<len(options) else len(body)]) for i,m in enumerate(options)]
                explanation=clean(solution[:answers[0].start()])
                # Retain all listed exam titles/years; only split the first explicit year.
                exam_name=header[4:].strip(" |,-–—")
                if len(stem)<15 or len(stem)>8000 or len(explanation)<5 or len(exam_name)<2 or any(not x or len(x)>6000 for x in choices) or len(set(x.casefold() for x in choices))!=5:
                    reason="incomplete_or_repeated_text"
                elif "\ufffd" in stem+"\n"+"\n".join(choices)+explanation:
                    reason="ocr_noise_or_extra_question"
                else:
                    accepted.append(dict(number=number,source_page=page,category=category,topic=topic,exam_year=year,exam_name=exam_name,stem=stem,choices=choices,correct=ord(answers[0].group(1).upper())-65,explanation=explanation))
        if reason:
            reviews.append(dict(page=page,number=number,reason=reason,excerpt=raw[:12000]))
    # Keep explicit labelled starts without a recognised solution in review.
    used={j for _,j,_,_,_,_ in candidates}
    for j,hi,year,header in heads:
        if j not in used:
            n=NUM.match(lines[j]);num=int(n.group(1))
            if num>0:
                reviews.append(dict(page=origins[j],number=num,reason="solution_missing",excerpt=text[starts[j]:min(len(text),starts[j]+1800)]))
    return accepted,reviews

def self_test():
    page1="|2024 KPSS - 2014 KPSS |\n4. Örnek soru metni aşağıdakilerden hangisidir?\nA) İlk B) İkinci ©) Üçüncü D) Dördüncü E) Beşinci\nÇözüm: Açıklama iki sayfaya uzanır."
    page2="1. Çözümdeki numaralı liste.\nCevap, C'dir.\nİ2023 Adli Hakimlik (Orijinal Soru) |\n5.. İkinci örnek soru metni aşağıdakilerden hangisidir?\nA) Bir\nB) İki\nO) Üç\nD) Dört\nE) Beş\nÇÖZÜM: Örnek açıklama.\nCEVAP-E\n6. Kaynağı bilinmeyen soru aşağıdakilerden hangisidir?\nA) Bir B) İki C) Üç D) Dört E) Beş\nÇözüm: Açıklama burada.\nCevap Adır."
    rows,review=parse_v2({9:page1,10:page2},"Test","Konu")
    assert len(rows)==2 and [x["correct"] for x in rows]==[2,4] and rows[0]["source_page"]==9
    assert rows[0]["exam_year"]==2024 and rows[0]["exam_name"].startswith("KPSS") and "2014 KPSS" in rows[0]["exam_name"]
    assert len(review)==1 and review[0]["reason"]=="exam_header_missing"
    bad="2024 KPSS\n7. Eksik şıklı örnek soru metni hangisidir?\nA) Bir B) İki D) Dört E) Beş\nÇözüm: Açıklama.\nCevap A'dır."
    rows,review=parse_v2({11:bad},"Test","Konu")
    assert not rows and review[0]["reason"]=="options_not_exactly_A_to_E"
    recovered="(2024KPSS |\n8. Örnek soru metni aşağıdakilerden hangisidir?\nA) Bir B) İki © Üç D) Dört E) Beş\n. Çözüm: Açıklama burada. Ce-\nvap C'dir.\n|2023 KPSS -\n2022 KPSS |\n9. İkinci örnek soru metni hangisidir?\nA) Bir B) İki C) Üç D) Dört E) Beş\ni Çözüm: Örnek açıklama.\nCevap B'dir."
    rows,reviews=parse_v2({12:recovered},"Test","Konu")
    assert len(rows)==2 and not reviews and [q["correct"] for q in rows]==[2,1]
    assert rows[0]["exam_year"]==2024 and rows[1]["exam_year"]==2023
    sts="2017 STS Hukuk Denklik\n| 1. Örnek soru metni aşağıdakilerden hangisidir?\nA) Bir B) İki Cc) Üç D) Dört E) Beş\nÇözüm: Örnek açıklama.\nCevap C'dir."
    rows,reviews=parse_v2({12:sts},"Test","Konu")
    assert len(rows)==1 and not reviews and rows[0]["exam_year"]==2017 and rows[0]["correct"]==2
    print("Quality parser self-test passed",flush=True)

def independent_page(args):
    """A separately rendered OCR pass, deliberately using a different segmentation."""
    import cv2
    import numpy as np
    pdf,page=args
    raster=subprocess.run(["pdftoppm","-f",str(page),"-l",str(page),"-singlefile","-scale-to","3900","-gray","-png",pdf],capture_output=True,timeout=120,check=True).stdout
    img=cv2.imdecode(np.frombuffer(raster,np.uint8),cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise RuntimeError("Page rendering failed")
    h,w=img.shape
    img=img[int(.06*h):int(.985*h),int(.025*w):int(.975*w)].copy()
    binary=cv2.adaptiveThreshold(img,255,cv2.ADAPTIVE_THRESH_GAUSSIAN_C,cv2.THRESH_BINARY,41,13)
    ink=255-binary
    rules=cv2.morphologyEx(ink,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(max(60,int(w*.15)),1)))
    binary[rules>0]=255
    ok,buffer=cv2.imencode(".png",binary)
    if not ok:
        raise RuntimeError("Page rendering failed")
    out=subprocess.run(["tesseract","stdin","stdout","-l","tur","--psm","4"],input=buffer.tobytes(),capture_output=True,timeout=180,check=True,env={**os.environ,"OMP_THREAD_LIMIT":"1"})
    return page,out.stdout.decode("utf-8",errors="replace")

def compare_fields(a,b):
    # NFC and whitespace only: punctuation, negation, digits and letters remain significant.
    def canon(v):
        return " ".join(unicodedata.normalize("NFC",str(v)).split())
    fields=("stem","exam_name","exam_year","correct","explanation","category","topic")
    mismatch=[f for f in fields if canon(a[f])!=canon(b[f])]
    mismatch += ["choices"] if [canon(x) for x in a["choices"]]!=[canon(x) for x in b["choices"]] else []
    return mismatch

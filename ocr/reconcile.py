"""Private OCR 4: targeted independent re-reading, exact consensus, conservative similarity triage."""
import os
import re
import subprocess
import unicodedata
from collections import Counter
from difflib import SequenceMatcher

FIELDS=("stem","choices","correct","explanation","exam_year","exam_name","category","topic")
def canon(v):
    if isinstance(v,list): return tuple(canon(x) for x in v)
    return " ".join(unicodedata.normalize("NFC",str(v)).split())

def tr_lower(s):
    return s.translate(str.maketrans({"I":"ı","İ":"i"})).lower()

def critical_signature(v):
    if isinstance(v,list): return tuple(critical_signature(x) for x in v)
    s=tr_lower(canon(v))
    # Preserve legal numbers, decimal values, Roman enumerations and polarity cues.
    return tuple(re.findall(r"\d+(?:[.,/]\d+)*|\b(?:[ivxlcdm]+|[ıivxlcdm]+)\b|\b(?:değil\w*|yanlış\w*|doğru\w*|olma\w*|bulunma\w*|yapılma\w*|verilme\w*|edilme\w*|sayılma\w*|almaz\w*|alamaz\w*|yok\w*|hariç|istisna\w*|ancak|yalnız\w*|sadece|en\s+az|en\s+çok|en\s+fazla|kural\s+olarak|zorunlu\w*)\b",s))

def similarity(a,b):
    if a["correct"]!=b["correct"] or a["exam_year"]!=b["exam_year"]: return 0.0
    pairs=[(a[f],b[f]) for f in ("stem","explanation","exam_name")]
    pairs+=list(zip(a["choices"],b["choices"]))
    return min(SequenceMatcher(None,canon(x),canon(y),autojunk=False).ratio() for x,y in pairs)

def reconcile(rows):
    """Field-level two-read agreement only; no fabricated or fuzzy-accepted text."""
    if len(rows)<2: return None,"single_pass_only",None
    if len({(r["source_page"],r["number"],r["category"],r["topic"]) for r in rows})!=1:
        return None,"identity_conflict",0.0
    best=max(similarity(a,b) for i,a in enumerate(rows) for b in rows[i+1:])
    # Explicit disagreement on any critical field across complete readings blocks auto staging.
    for field in ("correct","exam_year"):
        if len({canon(r[field]) for r in rows})!=1: return None,"critical_conflict:"+field,best
    for field in ("stem","choices","explanation","exam_name"):
        if len({critical_signature(r[field]) for r in rows})!=1:
            return None,"critical_conflict:"+field,best
    out=dict(rows[0])
    for field in FIELDS:
        values=Counter(canon(r[field]) for r in rows)
        value,count=values.most_common(1)[0]
        if count<2:
            label="99" if best>=.99 else "95" if best>=.95 else "90" if best>=.90 else "below90"
            return None,"similarity_"+label,best
        out[field]=next(r[field] for r in rows if canon(r[field])==value)
    if len(set(canon(x) for x in out["choices"]))!=5:
        return None,"repeated_choices",best
    out["verification"]="ocr_field_consensus"
    out["verification_reads"]=len(rows)
    return out,"field_consensus",best

def regional_page(args):
    import cv2
    import numpy as np
    pdf,page=args
    raster=subprocess.run(["pdftoppm","-f",str(page),"-l",str(page),"-singlefile","-scale-to","4200","-gray","-png",pdf],capture_output=True,timeout=120,check=True).stdout
    gray=cv2.imdecode(np.frombuffer(raster,np.uint8),cv2.IMREAD_GRAYSCALE)
    if gray is None: raise RuntimeError("Page rendering failed")
    h,w=gray.shape
    # Keep a larger vertical context, narrow side margins and preserve dotted blanks.
    gray=gray[int(.055*h):int(.987*h),int(.045*w):int(.955*w)].copy()
    ink=cv2.threshold(gray,170,255,cv2.THRESH_BINARY_INV)[1]
    rules=cv2.morphologyEx(ink,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(max(100,int(w*.32)),1)))
    gray[rules>0]=255
    # Split only at genuine wide whitespace bands; never cut through text.
    mask=(gray<175).sum(axis=1)
    blank=np.flatnonzero(mask<max(3,int(gray.shape[1]*.002)))
    bands=[]
    if len(blank):
        for gap in np.split(blank,np.where(np.diff(blank)>1)[0]+1):
            if len(gap)>=10: bands.append(int(gap[len(gap)//2]))
    edges=[0]
    for y in bands:
        if y-edges[-1]>=550 and gray.shape[0]-y>=150: edges.append(y)
    edges.append(gray.shape[0])
    result=[]
    for start,end in zip(edges,edges[1:]):
        region=gray[start:end,:]
        if (region<170).sum()<50: continue
        ok,buf=cv2.imencode(".png",cv2.copyMakeBorder(region,15,15,10,10,cv2.BORDER_CONSTANT,value=255))
        if not ok: raise RuntimeError("Region rendering failed")
        out=subprocess.run(["tesseract","stdin","stdout","-l","tur","--psm","6"],input=buf.tobytes(),capture_output=True,timeout=120,check=True,env={**os.environ,"OMP_THREAD_LIMIT":"1"})
        result.append(out.stdout.decode("utf-8",errors="replace"))
    return page,"\n".join(result)

def self_test():
    a=dict(source_page=10,number=1,category="Test",topic="Konu",stem="Aşağıdakilerden hangisi doğrudur?",choices=["Bir","İki","Üç","Dört","Beş"],correct=2,exam_year=2020,exam_name="KPSS",explanation="Örnek çözüm.")
    b={**a,"exam_name":"KPSS |"}
    c={**a,"explanation":"Örnek çözüm."}
    assert reconcile([a,b])[0] is None
    assert reconcile([a,b,c])[0]["exam_name"]=="KPSS"
    assert reconcile([a,a,{**a,"correct":3}])[0] is None
    assert reconcile([a,a,{**a,"stem":"Aşağıdakilerden hangisi yanlıştır?"}])[0] is None
    assert reconcile([a,a,{**a,"explanation":"Örnek çözüm 30."}])[0] is None
    assert reconcile([a])[0] is None
    print("OCR 4 consensus self-test passed",flush=True)

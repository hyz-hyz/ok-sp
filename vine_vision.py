"""Read the eight face-up cards at the Chinese 16:9 game table."""
from pathlib import Path
import cv2
import numpy as np
from vine_rules import Rules,mark_key

with np.load(Path(__file__).with_name('vine_hud.npz'),allow_pickle=False) as data:
    BANK={k:data[k] for k in data}
RANK_TEMPLATES=[(k.split('_')[1],t) for k,t in BANK.items() if k.startswith('rank_')]


def corr(a,t):
    return float(cv2.matchTemplate(a,t,cv2.TM_CCOEFF_NORMED).max())


def match(g,key,q=.80,region=None):
    t=BANK[key]
    h,w=t.shape
    x,y=BANK['xy_'+key]
    x1,y1,x2,y2=region or (x-4,y-4,x+w+4,y+h+4)
    area=g[y1:y2,x1:x2]
    _,strength,_,(u,v)=cv2.minMaxLoc(cv2.matchTemplate(area,t,cv2.TM_CCOEFF_NORMED))
    return strength>q and area[v:v+h,u:u+w].std()>.65*t.std()


def positions():
    return [round(351+73.5*j) for j in range(8)]


def lifted(g):
    # Bright scenery behind the hand can look like a raised card. Require the
    # pale strip immediately to the right of its printed rank as well.
    def raised(x):
        if np.mean(g[496:521,x+1:x+49]>174)<=.62:return False
        if np.mean(g[496:516,x+24:x+50]>211)>.78:return True
        # While pressed a moving card is darker, but the printed rank
        # is still adjacent to a uniform, light patch of the face.
        face=g[504:520,x+26:x+50]
        rank=g[506:520,x+1:x+17]
        return face.mean()>185 and face.std()<8 and np.mean(rank<100)>.035
    return tuple(i for i,x in enumerate(positions()) if raised(x))


def rank_at(g,x):
    return read_rank(g[536:567,x-4:x+29])


def read_rank(patch):
    scores={}
    for name,t in RANK_TEMPLATES:
        scores[name]=max(scores.get(name,0.),corr(patch,t))
    (k,p),(_,q)=sorted(scores.items(),key=lambda kv:-kv[1])[:2]
    return k,p,p-q


def has_quill(patch):
    # The suit overlaps the left side of the imprint. The right wing stays
    # visible. Require both matches at the same offset for a partial imprint.
    t=BANK['penmark']
    full=cv2.matchTemplate(patch,t,cv2.TM_CCOEFF_NORMED)
    if full.max()>.84:return True
    if full.max()<=.72:return False
    wing=cv2.matchTemplate(patch[:,17:],t[:,17:],cv2.TM_CCOEFF_NORMED)
    return bool(np.any((full>.72)&(wing>.90)))


def suit_at(img,x):
    return face_suit(img[537:652,x:x+76])


def face_suit(face):
    return read_suit(face[35:80,19:56],face[12:47,29:75])


def read_suit(patch,mark=None):
    h,s,v=cv2.split(cv2.cvtColor(patch,cv2.COLOR_BGR2HSV))
    def dominant(saturation):
        hist=np.histogram(h[(s>saturation)&(v<240)],bins=[0,10,34,64,100,149,169,181])[0]
        counts=[hist[0]+hist[6],hist[1],hist[3],hist[4]]
        m=max(counts)
        return ('RYGB'[counts.index(m)] if m>.82*sum(counts) else ''),m
    suit,n=dominant(48)
    if n>=105:return suit
    # Quill wings desaturate the symbol. Require a clear core and a larger
    # region of the same hue before accepting the muted part of the suit.
    if suit and n>=60 and mark is not None and has_quill(cv2.cvtColor(mark,cv2.COLOR_BGR2GRAY)):
        muted,area=dominant(34)
        if muted==suit and area>=210:return suit
    return ''


def table(g):
    return match(g,'table') and match(g,'wax') and match(g,'hand8',.74)


def enlarged_face(img,x,raised):
    # Hovering and selecting enlarge the same card at different heights.
    patch=img[492:625,x-6:x+82] if raised else img[526:663,x-7:x+83]
    return cv2.resize(patch,(76,115),interpolation=cv2.INTER_AREA)


def hovered(g,x):
    top=g[528:535,x+8:x+48].mean()
    return top>152 and top-g[518:525,x+8:x+48].mean()>55 and rank_at(g,x)[1]<.76


def read_hand(img,*,allow_selected=False):
    g=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)
    if not table(g):return ()
    raised=lifted(g)
    if raised:
        if not allow_selected or len(raised)>5:return ()
        if not (match(g,'play',.73) or match(g,'discard',.73)):return ()
    elif not match(g,'empty',.72):return ()
    return _read_faces(img,g,raised)


def _read_faces(img,g,raised):
    cards=[]
    for j,x in enumerate(positions()):
        if j in raised or hovered(g,x):
            face=enlarged_face(img,x,j in raised)
            rank,strength,margin=read_rank(cv2.cvtColor(face[:30,:29],cv2.COLOR_BGR2GRAY))
            suit=face_suit(face)
            # A pressed card can briefly grow past the normal raised size.
            # Check its extended top and left edges before using the larger crop.
            if (j in raised and (strength<.76 or margin<.05 or not suit)
                    and g[490:492,x+24:x+51].mean()>175 and g[495:508,x-12:x-8].mean()>180):
                face=cv2.resize(img[489:652,x-15:x+93],(76,115),interpolation=cv2.INTER_AREA)
                rank,strength,margin=read_rank(cv2.cvtColor(face[:30,:29],cv2.COLOR_BGR2GRAY))
                suit=face_suit(face)
        else:
            if g[539:562,x+3:x+25].mean()<155:return ()
            rank,strength,margin=rank_at(g,x)
            suit=suit_at(img,x)
        if not suit or strength<.76 or margin<.05:return ()
        cards.append(rank+suit)
    # Colour changes can leave two identical cards in separate slots.
    return tuple(cards)


# The selected seal is displayed at 1.69 times the size of the tray icon.
# The two conversion captions share all but two characters.
STAMP_ICONS={key:cv2.resize(BANK[key],None,fx=1.69,fy=1.69,interpolation=cv2.INTER_CUBIC)
             for key in ('moon','rose','quill')}


def stamp_symbol(g):
    if not match(g,'stamp_back') or not match(g,'hand8',.74):return None
    roi=g[205:316,1010:1126]
    hits=[name for name,t in STAMP_ICONS.items() if corr(roi,t)>.83]
    return hits[0] if len(hits)==1 else None


def stamp_caption(reader,img,g,name):
    words=reader.words(img,500,390,775,448,.74,3)
    text=''.join(t for t,_,_ in sorted(words,key=lambda row:row[1]))
    # A conflicting name vetoes the template even on a near-identical page.
    if '月牙' in text or '蔷薇' in text:
        suit={'moon':'月牙','rose':'蔷薇'}.get(name)
        return bool(suit and suit+'花色' in text and '转换' in text and
                    not ('月牙' in text and '蔷薇' in text))
    if name=='quill' and '添加' in text and '印记' in text and '+4' in text:return True
    # Used only after an independent match of the enlarged icon.
    return match(g,name+'_text',.87)


def stamp_cards(img,g):
    # The stamp tray shifts all eight slots up 32 px at 720p.
    shifted=np.roll(g,32,axis=0)
    raised=lifted(shifted)
    return _read_faces(np.roll(img,32,axis=0),shifted,raised),raised


def quill_marks(g,cards):
    raised=lifted(g)
    marks={}
    for j,x in enumerate(positions()):
        if j in raised or hovered(g,x):
            face=enlarged_face(g,x,j in raised)
            patch=face[12:47,29:75]
        else:patch=g[549:584,x+29:x+75]
        if has_quill(patch):marks[mark_key(cards,j)]='quill'
    return marks


SLOT_KEYS=('crown','blood','chain','even','saving','wind','partners','pair_mult','run_mult','heir','two_pair_mult')


def informants(g):
    order=[]
    for i in range(5):
        y=125+42*i
        patch=g[y-18:y+19,202:251]
        all_scores={key:corr(patch,BANK[key]) for key in SLOT_KEYS}
        all_scores['blood']=max(all_scores['blood'],corr(patch,BANK['blood2']),corr(patch,BANK['blood1']))
        all_scores['wind']=max(all_scores['wind'],corr(patch,BANK['wind4']))
        scores=sorted([(v,k) for k,v in all_scores.items()],reverse=True)
        if scores[0][0]>.82 and scores[0][0]-scores[1][0]>.024:
            order.append(scores[0][1])
        elif np.count_nonzero(g[y-17:y+17,248:264]>152)>65:
            order.append('unknown')
    return tuple(order)


def counters(v,img):
    import re
    def line(rect):
        words=v.words(img,*rect,.78,3) or v.words(img,*rect,.78,4) or v.words(img,*rect,.78,2)
        return ''.join(w[0] for w in words).replace(' ','').translate(str.maketrans('（）：','():'))
    score=re.fullmatch(r'我方:([0-9]{1,8})对方:([0-9]{1,8})',line((1009,89,1253,124)))
    discard=re.fullmatch(r'弃牌\(([0-9])\)',line((410,440,536,482)))
    play=re.fullmatch(r'出牌\(([1-9])\)',line((755,440,887,482)))
    step=re.fullmatch(r'回合([1-9][0-9]?)/([1-9][0-9]?)',line((1075,39,1181,75)))
    if (score and discard and play and step and int(score[2])>int(score[1])
            and int(step[1])<=int(step[2])):
        return tuple(map(int,(step[1],score[1],score[2],discard[1],play[1],step[2])))


def preview(v,img):
    text=''.join(w[0] for w in v.words(img,557,57,724,89,.72,3))
    return text.split(' ')[0].rstrip('级0123456789 ')

def stamps(g):
    found={}
    for x in (1047,1073,1099):
        for key in ('rose','moon','quill'):
            if match(g,key,.86,(x-23,151,x+24,205)):
                found[key]=x
    return found


def store_offers(v,img):
    import re
    tokens=v.words(img,286,180,993,487,.76,2)
    alternate=None
    gray=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)
    offers=[]
    for x,y in ((400,206),(760,206),(400,354),(760,354)):
        name=next((t for t,u,w in tokens if x<u<x+80 and abs(w-y)<11),'')
        def read_button(words):
            label=''.join(t for t,u,w in sorted(words,key=lambda row:row[1])
                          if x+134<u<x+209 and abs(w-y-112)<10)
            return re.fullmatch(r'([1-9])购买',label)
        m=read_button(tokens)
        if name and not m and any(t=='购买' and x+169<u<x+209 and abs(w-y-112)<10 for t,u,w in tokens):
            cut=gray[y+102:y+122,x+149:x+167]
            prices=[k for k in (2,3,4,5) if corr(cut,BANK['shop_'+str(k)])>.93]
            if len(prices)==1:
                offers.append((name,prices[0],x+185,y+112))
                continue
        if name and not m:
            if alternate is None:alternate=v.words(img,286,180,993,487,.76,2.6)
            if any(t==name and x<u<x+80 and abs(w-y)<11 for t,u,w in alternate):
                m=read_button(alternate)
        if name and m:offers.append((name,int(m[1]),x+185,y+112))
    return offers


def shop_funds(v,img):
    # A missed digit must never be taken as a confirmed zero balance.
    for scale in (4,3):
        t=v.words(img,225,22,288,63,.82,scale)
        if len(t)==1 and t[0][0].isdecimal():return int(t[0][0])
    return None


def shop_slot_empty(v,img,x,y):
    # The slot label sits to the left of the former purchase button. At
    # 720p OCR can confuse the first character of 暂无道具 with 曾.
    if (x,y) not in ((585,318),(945,318),(585,466),(945,466)):return False
    if np.count_nonzero(img[y-10:y+10,x-48:x+32]>140)>=24:return False
    words=v.words(img,x-154,y-39,x-81,y-4,.70,4)
    return len(words)==1 and words[0][0] in ('暂无道具','曾无道具')


def levels(v,img):
    from vine_rules import BASE
    tokens=v.words(img,520,210,752,552,.72,2.8)
    out={}
    for i,name in enumerate(BASE):
        y=236+36.8*i
        chips=[int(t) for t,x,h in tokens if abs(h-y)<11 and abs(x-581)<31 and t.isdigit()]
        multi=[int(t) for t,x,h in tokens if abs(h-y)<11 and abs(x-698)<31 and t.isdigit()]
        if len(chips)==1 and BASE[name][0]<=chips[0]<1000:
            if len(multi)==1 and BASE[name][1]<=multi[0]<200:out[name]=(chips[0],multi[0])
            elif chips[0]!=BASE[name][0]:
                r=round(y)
                for left,right,scale in ((665,733,5),(650,747,2),(650,747,3.5),(650,747,3)):
                    txt=v.words(img,left,r-17,right,r+17,.72,scale)
                    if (len(txt)==1 and txt[0][0].isdigit() and abs(txt[0][1]-699)<15
                            and BASE[name][1]<int(txt[0][0])<200):
                        out[name]=(chips[0],int(txt[0][0]))
                        break
    return out

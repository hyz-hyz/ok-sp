"""Visual steering for the recorded courses. Coordinates are in the 1280 x 720 client."""
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent
KEYS = ('W','A','S','D','Space','Shift')
COURSES = {
    'finance': ('四冠街金融区赛道',181),
    'cathedral': ('白日大道教堂北区赛道',220),
    'branch': ('四冠街公司分部赛道',261),
    'bridge': ('莫戈街桥前区赛道',301),
}


def quality(a,t):
    return cv2.minMaxLoc(cv2.matchTemplate(a,t,cv2.TM_CCOEFF_NORMED))[1]


def progress(g,t):
    # Locate the percent sign first so 8 and 80 cannot be confused.
    scores = [quality(g[79:104,x-2:x+23],t['percent']) for x in (43,57,71)]
    count = int(np.argmax(scores))+1
    if max(scores)<.76:
        return None
    n = 0
    for x in (28,42,56)[:count]:
        roi = g[80:102,x-1:x+15]
        vals = [quality(roi,d) for d in t['digits']]
        high,second = sorted(vals,reverse=True)[:2]
        if high<.75 or high-second<.10:
            return None
        n = n*10+int(np.argmax(vals))
    return n if n<=100 else None


def race_hud(g,t):
    return (quality(g[112:140,17:69],t['clock'])>.63
            and quality(g[638:679,501:546],t['speed'])>.64
            and quality(g[75:108,89:130],t['lap'])>.57)


def features(img):
    # Exclude the player name, task list, UID and speed gauge. Give the track
    # and side barriers more weight than the rider in the lower centre.
    area = cv2.resize(img[110:578,80:1060],(192,96),interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(area,cv2.COLOR_BGR2HSV)
    h,s,v = cv2.split(hsv)
    gold = (h<35)&(h>9)&(s>118)&(v>116)
    red = ((h<9)|(h>170))&(s>124)&(v>93)
    edges = cv2.Canny(v,65,156)
    texture = cv2.resize(np.dstack([v,edges,gold*255,red*255]).astype(np.float32),
                         (24,12),interpolation=cv2.INTER_AREA)
    texture[:3,-1:]=0
    texture[5:,7:13] *= .20
    texture[:,:,0] -= texture[:,:,0].mean()
    texture *= [1,.88,1.45,1.35]
    f = texture.ravel()
    return f/max(np.linalg.norm(f),1.)


def get_hud():
    with np.load(ROOT/'race_hud.npz',allow_pickle=False) as z:
        return {k:z[k] for k in z}


class Guide:
    """Match both laps near the observed percent, using a soft time prior within each bend."""
    def __init__(self,lap=None,course='cathedral'):
        if course not in COURSES:
            raise ValueError('未适配的赛道')
        self.course=course
        with np.load(ROOT/f'{course}.npz',allow_pickle=False) as d:
            keep=np.ones(len(d['frame']),dtype=bool)
            if course=='cathedral':
                # The second lap included a collision and a reversal at 96%.
                keep=(d['frame']<22039)|(d['frame']>22056)
            if lap is not None:
                keep &= d['pct']//50==lap
            self.p=d['pct'][keep]
            self.f=d['view'][keep].astype('f')
            self.labels=d['controls'][keep]
            self.ms=d['ms'][keep]
        self.high=-1
        self.cursor={}
        self.last_advance=None
        self.last_boost=-10.
        self.previous=0.
        self.fork=None

    def keys(self,pct,feature,now):
        if pct is None or pct>=100 or not -1<=pct-self.high<=1:
            return set()
        if self.high<0 and pct!=0:
            return set()
        if pct>self.high:
            self.high=pct
            self.last_advance=now
        part=self.high%50
        distance=np.abs(self.p%50-part)
        ids=np.flatnonzero(distance<=1)
        sim=np.einsum('ij,j->i',self.f[ids],feature)
        if sim.max()<.29:
            return set()
        votes=[]
        for lap in (0,1):
            take=self.p[ids]//50==lap
            ix=ids[take]
            if not len(ix):
                continue
            score=sim[take]-.115*distance[ix]
            if lap in self.cursor:
                ref,ts=self.cursor[lap]
                delta=np.abs(self.ms[ix]-ref-(now-ts)*1000)
                score-=np.minimum(delta/1000,.95)*.15
            j=score.argmax()
            self.cursor[lap]=self.ms[ix[j]],now
            # Local temporal smoothing avoids single-sample flicker between turns.
            window=np.abs(self.ms[ix]-self.ms[ix[j]])<400
            local=self.labels[ix[window]].mean(axis=0)
            control=.72*self.labels[ix[j]]+.28*local
            votes.append((score[j]+.035*(lap==self.high//50),control))
        weights,actions=zip(*votes)
        # The portico and outer lane have opposite steering near the fork.
        # Stay on the visually matched route until the paths merge.
        if self.course=='cathedral' and 2<=part<=5 and len(votes)==2:
            winner=int(np.argmax(weights))
            if self.fork is None or weights[winner]>weights[self.fork]+.13:
                self.fork=winner
            control=actions[self.fork]
        else:
            self.fork=None
            control=np.average(actions,axis=0,weights=np.exp(np.array(weights)*8))
        steering=control[3]-control[1]
        keys={'W'}
        if abs(steering)>(.23 if steering*self.previous>0 else .35):
            keys.add('D' if steering>0 else 'A')
            self.previous=steering
        else:
            self.previous=0
        if control[4]>.38:
            keys.add('Space')
        if control[5]>.25 and len(keys)==1 and now-self.last_boost>2.0:
            self.last_boost=now
        if now-self.last_boost<.15 and len(keys)==1:
            keys.add('Shift')
        return keys

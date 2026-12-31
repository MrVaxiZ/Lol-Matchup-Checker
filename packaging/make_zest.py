"""Draws Zest, the orange with the long peel hair, in every mood (needs cairosvg: pip install cairosvg).

    python packaging/make_zest.py

Writes lol_matchup_checker/assets/zest-<mood>.webp, transparent and cut to where something is. Every mood is a loop:
t goes from 0 to 1 and ends where it began.
"""
import io
import math
from multiprocessing import Pool
from pathlib import Path

from PIL import Image

O,OD,CR,CRD,SK,INK="#f7921e","#dd7413","#ffe9c4","#f3cf95","#fff3dc","#3a1f10"
G1,G2,GD,GOLD="#5fae57","#74c46b","#3f8a3a","#ffcf4a"
S=lambda x:math.sin(2*math.pi*x)
C=lambda x:math.cos(2*math.pi*x)
def bez(P0,P1,P2,P3): return lambda t:tuple((1-t)**3*a+3*(1-t)**2*t*b+3*(1-t)*t*t*c+t**3*d for a,b,c,d in zip(P0,P1,P2,P3))
def ribbon(B,turns=3.25,ph=.25,R0=60,W=44,taper=.45,N=360):
    def pt(t):
        e=2e-3; a,b=B(max(0,t-e)),B(min(1,t+e)); dx,dy=b[0]-a[0],b[1]-a[1]; l=math.hypot(dx,dy) or 1; tx,ty=dx/l,dy/l
        x,y=B(t); th=2*math.pi*(ph+turns*t); R=R0*(1-taper*t)
        return x-ty*R*math.cos(th),y+tx*R*math.cos(th),tx,ty,math.sin(th)
    w=lambda t:W*(1-.35*t)*(((1-t)/.1)**.6 if t>.9 else 1)
    segs=[];cur=[];s0=None
    for i in range(N+1):
        t=i/N;p=pt(t);s=p[4]>=0
        if s0 is not None and s!=s0: cur.append((t,p));segs.append((s0,cur));cur=[]
        cur.append((t,p));s0=s
    segs.append((s0,cur))
    def poly(seg,o1,o2):
        a=[(p[0]+p[2]*w(t)*o1,p[1]+p[3]*w(t)*o1) for t,p in seg];b=[(p[0]+p[2]*w(t)*o2,p[1]+p[3]*w(t)*o2) for t,p in seg]
        return "M"+" L".join(f"{x:.1f} {y:.1f}" for x,y in a[::3]+[a[-1]]+[b[-1]]+b[::-3])+"z"
    out=[]
    for f,s in segs:
        if not f: out+= [f'<path d="{poly(s,-.5,.5)}" fill="{CR}" stroke="{CR}" stroke-width="1.5" stroke-linejoin="round"/>',f'<path d="{poly(s,.28,.5)}" fill="{CRD}"/>']
    for f,s in segs:
        if f: out+= [f'<path d="{poly(s,-.5,.62)}" fill="{CR}" stroke="{CR}" stroke-width="1.5" stroke-linejoin="round"/>',f'<path d="{poly(s,-.5,.5)}" fill="{O}" stroke="{O}" stroke-width="1.5" stroke-linejoin="round"/>',f'<path d="{poly(s,-.5,-.3)}" fill="{OD}"/>']
    return "".join(out)
def strap(B,w=22,n=46,sub=6):
    """Flat strips of peel that cross over each other, like the P of the logo."""
    out=[]
    for i in range(n):
        ts=[(i+j/sub)/n for j in range(sub+1)]; ts=[max(0,ts[0]-.35/n)]+ts[1:-1]+[min(1,ts[-1]+.35/n)]; u=i/n; k=1 if u<.8 else max(.25,1-(u-.8)/.2*.75)
        d="M"+" L".join("%.1f %.1f"%B(x) for x in ts)
        for c,m in ((OD,w+7),(O,w),(CR,w*.3)): out.append(f'<path d="{d}" fill="none" stroke="{c}" stroke-width="{m*k:.1f}" stroke-linecap="{'round' if i in (0,n-1) else 'butt'}" stroke-linejoin="round"/>')
    return "".join(out)
def line(d,c=INK,w=3.4): return f'<path d="{d}" fill="none" stroke="{c}" stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round"/>'
def eyes(kind,open_=1.0,look=(0,0)):
    o=[]
    for x,s in ((412,-1),(460,1)):
        if kind=="open" and open_>.25:
            ry=15*open_;top=178-ry-6*open_
            o.append(f'<ellipse cx="{x}" cy="178" rx="11.5" ry="{ry:.1f}" fill="{INK}"/><circle cx="{x+3.5+look[0]}" cy="{178-6*open_+look[1]:.1f}" r="{4.8*open_:.1f}" fill="#fff"/><circle cx="{x-3.5+look[0]}" cy="{178+6*open_+look[1]:.1f}" r="{2.4*open_:.1f}" fill="#fff"/>')
            o.append(line(f"M{x-11*s} {top+11*open_:.1f} Q{x} {top:.1f} {x+13*s} {top+13*open_:.1f} q{4*s} 0 {7*s} -5 M{x+13*s} {top+19*open_:.1f} q{5*s} 1 {9*s} -2"))
        elif kind=="happy": o.append(line(f"M{x-12} 184 Q{x} 164 {x+12} 184",w=4.5)+line(f"M{x+13*s} 181 l{8*s} -3",w=3.2))
        elif kind=="dizzy":
            pts=[(x+(1.5+11*i/40)*C(i/40*2.4+look[0])*1,178+(1.5+11*i/40)*S(i/40*2.4+look[0])) for i in range(41)]
            o.append(line("M"+" L".join(f"{a:.1f} {b:.1f}" for a,b in pts),w=3))
        else: o.append(line(f"M{x-12} 178 Q{x} 190 {x+12} 178",w=4)+line(f"M{x+11*s} 182 l{7*s} 5 M{x+5*s} 185 l{4*s} 7",w=3))
    return "".join(o)
MOUTH={"open":'<path d="M422 202 Q436 207 450 202 Q448 224 436 224 Q424 224 422 202z" fill="#8c2f1c"/><path d="M428 217 Q436 211 444 217 Q441 224 436 224 Q431 224 428 217z" fill="#ff8f86"/>',
 "sleep":'<ellipse cx="436" cy="210" rx="5.5" ry="6.5" fill="#8c2f1c"/>',"brave":line("M424 212 Q437 203 451 209",w=4),"wavy":line("M420 210 q5 -7 10 0 t10 0 t10 0",w=4)}
def limb(a,q,b,hand=True):
    s=line(f"M{a[0]} {a[1]} Q{q[0]:.1f} {q[1]:.1f} {b[0]:.1f} {b[1]:.1f}",OD,10)
    return s+(f'<circle cx="{b[0]:.1f}" cy="{b[1]:.1f}" r="9" fill="{O}"/>' if hand else "")
def shoe(x,y,r,rx=16,ry=10): return f'<ellipse cx="{x:.1f}" cy="{y:.1f}" rx="{rx}" ry="{ry}" fill="{G1}" transform="rotate({r:.1f} {x:.1f} {y:.1f})"/>'
def head(face,bow=0):
    return f'''<circle cx="432" cy="172" r="86" fill="{O}"/><path d="M354 208 A86 86 0 0 0 514 198 Q480 240 430 240 Q384 238 354 208z" fill="{OD}"/>
<path d="M389 128 C366 150 362 196 384 222 C410 246 462 244 486 220 C506 196 506 158 490 132 C470 150 430 152 412 118 C406 124 398 128 389 128z" fill="{SK}" stroke="{CR}" stroke-width="7" stroke-linejoin="round"/>
<path d="M412 112 C428 152 472 152 494 128 C484 104 460 90 436 88 C424 90 414 98 412 112z" fill="{O}"/><path d="M413 116 C404 126 394 130 382 130 C386 112 400 98 416 92z" fill="{O}"/>
<ellipse cx="395" cy="203" rx="10" ry="6" fill="#ff9d7a"/><ellipse cx="478" cy="203" rx="10" ry="6" fill="#ff9d7a"/>{face}
<g fill="{OD}"><circle cx="452" cy="102" r="2"/><circle cx="466" cy="112" r="2"/><circle cx="440" cy="98" r="2"/><circle cx="456" cy="122" r="2"/><circle cx="508" cy="160" r="2"/><circle cx="511" cy="176" r="2"/></g>'''+bow_(bow)
def bow_(a): return f'''<g transform="rotate({a:.1f} 384 104)"><path d="M384 106 C366 72 340 74 334 88 C332 104 356 116 384 106z" fill="{G1}"/>{line("M378 102 Q360 90 344 90",GD,2.5)}</g><g transform="rotate({-a:.1f} 384 104)"><path d="M384 106 C384 68 408 54 422 64 C430 80 410 102 384 106z" fill="{G2}"/>{line("M388 98 Q398 78 414 70",GD,2.5)}</g><circle cx="384" cy="104" r="8" fill="{GD}"/>'''
def placed(inner,dx=0,dy=0,rot=0,sx=1,sy=1,base=258):
    return f'<g transform="translate({432+dx:.2f} {base+dy:.2f}) rotate({rot:.2f}) scale({sx:.4f} {sy:.4f}) translate(-432 {-base})">{inner}</g>'
def spot(x,y,dx=0,dy=0,rot=0,sx=1,sy=1,base=258):
    a=math.radians(rot);u,v=(x-432)*sx,(y-base)*sy
    return 432+dx+u*math.cos(a)-v*math.sin(a),base+dy+u*math.sin(a)+v*math.cos(a)
def shadow(k=1,y=338): return f'<ellipse cx="432" cy="{y}" rx="{62*k:.1f}" ry="{7*k:.1f}" fill="#0c1116"/>'
def star(x,y,r): return f'<path d="M{x} {y-r:.1f} Q{x} {y} {x+r:.1f} {y} Q{x} {y} {x} {y+r:.1f} Q{x} {y} {x-r:.1f} {y} Q{x} {y} {x} {y-r:.1f}z" fill="{CR}"/>' if r>.6 else ""
def blink(t,at): 
    d=min(abs(t-at),1-abs(t-at)); return 1 if d>.035 else max(.05,d/.035)

def sleep(t):
    b=S(t); k=dict(dy=66,rot=-7+.8*b,sx=1+.012*b,sy=1-.022*b)
    p=spot(366,205,**k); by=2.5*b
    hair=ribbon(bez(p,(268,336+by),(420,340+by),(566,290+by)),turns=3.5,ph=.62,R0=26,W=40,taper=.25)
    z=""
    for i in range(3):
        u=(t+i/3)%1; a=min(1,4*u,3*(1-u)); s=9+13*u; x=512+42*u+7*S(u*1.5); y=170-118*u
        z+=f'<g opacity="{a:.2f}">{line(f"M{x:.1f} {y:.1f} h{s:.1f} l{-s:.1f} {s:.1f} h{s:.1f}",CR,4)}</g>'
    return shadow(1.75,340)+placed(head(eyes("closed")+MOUTH["sleep"],bow=2*b),**k)+hair+z
def select(t):
    u=(2*t)%1; h=math.sin(math.pi*min(1,max(0,(u-.14)/.72)))if .14<u<.86 else 0
    g=u if u<.14 else (1-u if u>.86 else .14); q=1-g/.14 if h==0 else 0
    k=dict(dy=18-64*h+7*q,rot=3*S(t),sx=1+.09*q-.03*h,sy=1-.11*q+.035*h)
    late=S(2*t-.16); p=spot(378,140,**k)
    hair=ribbon(bez(p,(300,p[1]-80-20*late),(214,p[1]+108+34*late),(86,p[1]-30-52*late)),ph=.25+.05*S(2*t))
    w=S(4*t)
    limbs=limb((504,186),(532+4*w,172),(536+13*w,140-3*abs(w)))+line(f"M404 250 Q{392-6*h:.1f} 270 {390-18*h:.1f} {292-20*h:.1f} M462 250 Q{472+4*h:.1f} 270 {470+2*h:.1f} {292-4*h:.1f}",OD,10)+shoe(386-22*h,294-20*h,14*h+60*h)+shoe(476,295-2*h,10*h)
    arm=limb((362,214),(346,236+6*w),(322,228-12*h))
    return shadow(1.12-.38*h)+hair+placed(limbs+head(eyes("open",blink(t,.42))+arm+MOUTH["open"],bow=9*late),**k)
def smooth(t,a,b): 
    u=max(0,min(1,(t-a)/(b-a))); return u*u*(3-2*u)
def ahead(t):
    """The boss: nothing is in a hurry. Once per loop she straightens her sunglasses, and they flash."""
    b=S(2*t); reach=smooth(t,.42,.54)-smooth(t,.70,.84); push=smooth(t,.55,.60)-smooth(t,.63,.70)
    k=dict(dy=22,rot=-4+1.6*S(t)-2*reach,sx=1+.010*b,sy=1-.016*b); p=spot(372,132,**k)
    hair=ribbon(bez(p,(306,40+14*S(t)),(222,238+22*S(t-.14)),(84,96+26*S(t-.28))),ph=.25+.05*S(t),R0=58)
    crown=f'<g transform="translate(452 {91-1.5*b:.1f}) rotate(9)"><path d="M-32 0 L-38 -38 L-17 -19 L0 -46 L17 -19 L38 -38 L32 0 Q0 8 -32 0z" fill="{GOLD}"/><path d="M-32 0 Q0 8 32 0 L33 -10 Q0 -2 -33 -10z" fill="#e0a526"/><circle cx="-38" cy="-40" r="5" fill="{GOLD}"/><circle cx="0" cy="-49" r="5.500" fill="{GOLD}"/><circle cx="38" cy="-40" r="5" fill="{GOLD}"/><circle cx="0" cy="-17" r="5" fill="#e2574c"/><circle cx="-20" cy="-9" r="2.600" fill="#8fd3f4"/><circle cx="20" cy="-9" r="2.600" fill="#8fd3f4"/></g>'
    lens=lambda x,s:f"M{x-21} 164 H{x+21} Q{x+22} 192 {x+4*s} 194 Q{x-20} 194 {x-21} 164z"
    g=(t-.60)/.16; sweep=""
    if 0<g<1:
        gx=378+120*g; sweep=f'<clipPath id="lens"><path d="{lens(411,1)} {lens(461,-1)}"/></clipPath><g clip-path="url(#lens)"><path d="M{gx:.1f} 160 h16 l-16 38 h-16z M{gx+22:.1f} 160 h6 l-16 38 h-6z" fill="#fff" opacity=".75"/></g>'
    shine=star(478,167,21*math.sin(math.pi*(t-.70)/.16)).replace(CR,'#ffffff') if .70<t<.86 else ""
    glasses=f'<g transform="translate(0 {-3.5*push:.1f})"><path d="M372 163 L392 166 M480 166 L504 161" stroke="#0d1116" stroke-width="5" stroke-linecap="round"/><path d="{lens(411,1)} {lens(461,-1)}" fill="#10151b" stroke="#10151b" stroke-width="4" stroke-linejoin="round"/><path d="M388 164 H484" stroke="{GOLD}" stroke-width="4" stroke-linecap="round"/><path d="M398 173 l-3 11 M448 173 l-3 11" stroke="#4d5c6b" stroke-width="4" stroke-linecap="round"/>{sweep}</g>'
    brow=line(f"M448 {153-3*push:.1f} Q464 {144-4*push:.1f} 479 {152-3*push:.1f}",INK,4.5)
    smirk=line("M420 209 Q438 219 454 204",INK,4.5)+line("M452 201 q5 1 6 5",INK,3.2)
    chain='<path d="M378 226 Q432 262 488 224" fill="none" stroke="#e0a526" stroke-width="6" stroke-linecap="round"/><path d="M378 226 Q432 262 488 224" fill="none" stroke="#ffe08a" stroke-width="3" stroke-linecap="round" stroke-dasharray="1 7"/>'
    pend=f'<g transform="translate(433 246) rotate({5*S(t-.1):.1f})"><circle cx="0" cy="11" r="13" fill="{GOLD}" stroke="#e0a526" stroke-width="3"/><path d="M-3.500 18 V8 a4.500 4.500 0 1 1 4.500 4.500" fill="none" stroke="{OD}" stroke-width="3.600" stroke-linecap="round"/></g>'
    mix=lambda u,a,b:tuple(x+(y-x)*u for x,y in zip(a,b))
    hip=limb((506,190),(562,196),(499,238))
    q,h=mix(reach,(304,204),(330,240)),mix(reach,(366,239),(385,190-3.5*push))
    arm=limb((358,214),q,h)
    tap=max(0,S(4*t))*(1-reach); limbs=line("M404 250 Q398 270 392 292 M462 250 Q472 268 478 292",OD,10)+shoe(385,295,0)+shoe(486,295-2*tap,-14*tap)
    st="".join(star(x,y,r*max(0,S(t+f))).replace(CR,GOLD) for x,y,r,f in ((590,110,11,0),(604,214,8,.35),(560,58,7,.6),(196,238,8,.8)))
    return shadow(1.2)+hair+placed(limbs+hip+head(glasses+brow+smirk+chain,bow=4*b)+crown+pend+arm+shine,**k)+st
def behind(t):
    sh=1.6*S(9*t)*(1 if t<5/9 else 0); b=S(2*t); k=dict(dy=22,rot=-3+.6*S(t),sx=1+.008*b,sy=1-.014*b)
    p=spot(364,140,**k); sw=S(t)
    hair=ribbon(bez(p,(286,150),(312+8*sw,262),(286+20*sw,336)),turns=2.6,ph=.3+.02*sw,R0=34,W=36,taper=.35)
    up=0 if t<5/9 else math.sin(math.pi*(t-5/9)/(4/9))
    fist=limb((504,196),(540+3*up,206-10*up),(534+sh+4*up,164-38*up+sh*.5))
    fist+=line(f"M{529+sh+4*up:.1f} {161-38*up:.1f} h9 M{529+sh+4*up:.1f} {166-38*up:.1f} h9",OD,2.2)
    brow=line("M398 158 L423 165 M474 158 L449 165",INK,4.5)
    limbs=line("M404 250 Q400 270 398 292 M462 250 Q466 270 468 292",OD,10)+shoe(392,295,0)+shoe(475,295,0)
    d=(1.5*t)%1 if t<2/3 else 0; drop=f'<path d="M508 {112+34*d:.1f} q-8 12 0 17 q8 -5 0 -17z" fill="#8fd3f4" opacity="{max(0,min(1,5*d,4*(1-d))):.2f}"/>'
    arm=limb((362,214),(338,232),(352,250))
    return shadow(1.12)+hair+placed(limbs+fist+head(eyes("open",.86*blink(t,.8),(0,0))+brow+arm+MOUTH["brave"],bow=-14+2*sw)+drop,**k)
def lost(t):
    a=S(t); k=dict(dy=22,rot=5*a)
    p=spot(376,132,**k)
    def axis(u):
        # a knot of loops next to her head, and the rest hangs out of it
        x,y=bez(p,(330,70),(246,84),(262,292))(u); th=2*math.pi*(2.7*u+.3); r=66*math.sin(math.pi*min(1,u/.92))**1.25
        return x+r*math.cos(th)+7*a*u,y+r*.78*math.sin(th)+4*S(t+u)
    hair=strap(axis)
    hx,hy=spot(536,196,**k); s=9*S(t-.1); px,py=hx+8+s,hy+62
    cable=line(f"M{hx:.1f} {hy:.1f} C{hx+4:.1f} {hy+20:.1f} {px-6:.1f} {py-34:.1f} {px:.1f} {py-10:.1f} M{hx:.1f} {hy:.1f} C{hx+20:.1f} {hy-46:.1f} {hx+54:.1f} {hy-30:.1f} 652 {hy-70:.1f}","#8593a3",5)
    plug=f'<g transform="translate({px:.1f} {py:.1f}) rotate({-s:.1f})"><rect x="-11" y="-12" width="22" height="20" rx="5" fill="#c3ccd6"/><path d="M-5 8 v10 M5 8 v10" stroke="#8593a3" stroke-width="4" stroke-linecap="round"/></g>'
    f=(4*t)%1; spark=line(f"M{px-14:.1f} {py+22:.1f} l-7 6 M{px:.1f} {py+26:.1f} v9 M{px+14:.1f} {py+22:.1f} l7 6",GOLD,3.5) if f<.4 else ""
    limbs=limb((504,200),(528,212),(536,196))+line("M404 250 Q400 270 398 292 M462 250 Q466 270 468 292",OD,10)+shoe(392,295,0)+shoe(475,295,0)
    arm=limb((362,214),(338,236),(330,212+4*a))
    return shadow(1.12)+hair+cable+placed(limbs+head(eyes("dizzy",look=(t,0))+arm+MOUTH["wavy"],bow=16*S(2*t)),**k)+plug+spark
def win(t):
    """You won: hands up."""
    b=S(2*t); k=dict(dy=-6+9*b,rot=4*S(t)); p=spot(378,136,**k)
    hair=ribbon(bez(p,(318,-20+12*S(t)),(236,190+26*S(t-.12)),(110+14*S(t),22+30*S(t-.22))),ph=.25+.06*S(t),R0=58)
    crown=f'<g transform="translate(456 {90-2.5*max(0,S(2*t-.1)):.1f}) rotate(15)"><path d="M-30 0 L-35 -35 L-16 -18 L0 -42 L16 -18 L35 -35 L30 0 Q0 8 -30 0z" fill="{GOLD}"/><path d="M-30 0 Q0 8 30 0 L31 -9 Q0 -1 -31 -9z" fill="#e0a526"/><circle cx="-35" cy="-37" r="4.500" fill="{GOLD}"/><circle cx="0" cy="-45" r="5" fill="{GOLD}"/><circle cx="35" cy="-37" r="4.500" fill="{GOLD}"/><circle cx="0" cy="-15" r="4.500" fill="#e2574c"/></g>'
    w=S(2*t-.05)
    limbs=limb((504,186),(540,176),(548+5*w,138-9*w))+line(f"M404 250 Q394 272 {380-4*b:.1f} {276+4*b:.1f} M462 250 Q474 268 {472+3*b:.1f} {288+4*b:.1f}",OD,10)+shoe(372-4*b,276+4*b,76)+shoe(478+3*b,293+4*b,14)
    arm=limb((362,210),(328,214),(318-5*w,180+9*w))
    st="".join(star(x,y,r*max(0,S(t+f))) for x,y,r,f in ((574,92,13,0),(590,196,9,.3),(300,262,10,.55),(556,284,11,.75),(150,196,9,.4),(236,54,8,.15)))
    return shadow(.8-.06*b)+hair+placed(limbs+head(eyes("happy")+arm+MOUTH["open"],bow=6*b)+crown,**k)+st
def lose(t):
    """You lost: she sits on the floor and cries her eyes out."""
    sob=S(6*t); b=S(t); k=dict(dy=60+1.6*sob,rot=2.5*b,sx=1+.010*sob,sy=1-.016*sob); p=spot(366,146,**k)
    hair=ribbon(bez(p,(300,176+3*sob),(330,322),(176,324+2*sob)),turns=2.9,ph=.32+.01*sob,R0=30,W=36,taper=.3)
    puddle=f'<ellipse cx="432" cy="344" rx="{116+5*S(t)}" ry="12" fill="#2d5f7d"/><ellipse cx="432" cy="343" rx="{98+5*S(t)}" ry="8.500" fill="#4b93b8"/>'
    for f in (0,.5):
        u=(2*t+f)%1; puddle+=f'<ellipse cx="{352 if f else 516}" cy="343" rx="{4+20*u:.1f}" ry="{1+3.500*u:.1f}" fill="none" stroke="#bfe6f7" stroke-width="2" opacity="{(1-u):.2f}"/>'
    e=""
    for x,s in ((410,-1),(462,1)):
        e+=line(f"M{x-13} 172 Q{x} 184 {x+13} 172",INK,4.5)+line(f"M{x+12*s} 175 l{8*s} 4 M{x+7*s} 179 l{5*s} 6",INK,3)+line(f"M{x-12*s} {156-1.5*sob:.1f} Q{x} {154-1.5*sob:.1f} {x+11*s} {164-1.5*sob:.1f}",INK,4)
    wob=1.6*S(12*t); tears=""
    for x,s in ((406,-1),(466,1)):
        d=f"M{x-7} 180 Q{x-9+wob:.1f} 204 {x-10+3*s} 232 Q{x+3*s} 239 {x+10+3*s} 232 Q{x+9+wob:.1f} 204 {x+7} 180 Q{x} 187 {x-7} 180z"
        tears+=f'<path d="{d}" fill="#8fd3f4"/>'
        for f in (0,.5):
            u=(3*t+f)%1; tears+=f'<path d="M{x+s*1.5:.1f} {188+30*u:.1f} v9" stroke="#e3f6fd" stroke-width="4" stroke-linecap="round" opacity="{min(1,4*u,4*(1-u)):.2f}"/>'
    m=1+.10*sob; mouth=f'<g transform="translate(436 213) scale(1 {m:.3f})"><path d="M-15 8 Q-17 -9 0 -10 Q17 -9 15 8 Q8 3 0 5 Q-8 3 -15 8z" fill="#8c2f1c" stroke="#8c2f1c" stroke-width="3" stroke-linejoin="round"/><path d="M-8 3 Q0 -4 8 3 Q0 1 -8 3z" fill="#ff8f86"/></g>'
    fly=""
    for i in range(6):
        s=-1 if i%2 else 1; u=(2*t+i/6)%1; x0,y0=spot(436+52*s,170,**k); x=x0+s*(22+112*u+8*(i%3)); y=y0-96*u*(1+.15*(i%3))+190*u*u
        fly+=f'<path d="M{x:.1f} {y-11:.1f} q-11 15 0 22 q11 -7 0 -22z" fill="#8fd3f4" opacity="{min(1,6*u,5*(1-u)):.2f}" transform="rotate({s*(60-115*u)+(180 if u<0 else 0):.0f} {x:.1f} {y:.1f})"/>'
    lx=2*sob; legs=line(f"M398 300 Q376 312 366 328 M466 300 Q490 312 500 328",OD,10)+shoe(360,328+.8*sob,-62,16,11)+shoe(506,328-.8*sob,62,16,11)
    arms=limb((360,214),(334,222+lx),(340,250+lx))+limb((505,206),(532,216+lx),(528,246+lx))
    return puddle+hair+placed(head(e+tears+mouth,bow=-20+3*sob)+arms,**k)+legs+fly
MOODS={"waiting":(sleep,3.6),"champ-select":(select,1.44),"far-ahead":(ahead,3.6),"behind":(behind,3.6),"disconnected":(lost,2.4),"win":(win,2.4),"lose":(lose,2.4)}
FPS = 20
# mood -> (size, how many pictures: None for the whole loop). A still one is enough where she doesn't move (zest_gui.py).
WANTED = {"waiting": (.75, None), "champ-select": (.6, None), "far-ahead": (.55, None), "behind": (.55, 1), "disconnected": (.6, None),
          "win": (.6, None), "lose": (.6, None)}


def frame(mood, t, scale):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="42 -16 604 384" width="{604 * scale:.0f}" height="{384 * scale:.0f}">'
            + MOODS[mood][0](t) + "</svg>")


def picture(job):
    import cairosvg

    return cairosvg.svg2png(bytestring=frame(*job).encode())


if __name__ == "__main__":
    assets = Path(__file__).resolve().parent.parent / "lol_matchup_checker" / "assets"
    with Pool() as pool:
        for mood, (scale, only) in WANTED.items():
            n = round(MOODS[mood][1] * FPS)
            jobs = [(mood, i / n, scale) for i in range(only or n)]
            frames = [Image.open(io.BytesIO(png)).convert("RGBA") for png in pool.map(picture, jobs, 4)]
            boxes = [f.getbbox() for f in frames]
            box = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
            frames = [f.crop(box) for f in frames]
            path = assets / f"zest-{mood}.webp"
            frames[0].save(path, save_all=True, append_images=frames[1:], duration=1000 // FPS, loop=0, quality=80, method=6)
            print(f"{path.name}: {len(frames)} pictures, {frames[0].width}x{frames[0].height}, {path.stat().st_size // 1024} KB")

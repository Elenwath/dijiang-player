"""Date-free tag similarity. Only the precomputed public profiles use a name index."""
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import combinations
from math import log, log1p, sqrt
from pathlib import Path
import re
import unicodedata
from zipfile import BadZipFile
import numpy as np


# Alternate spellings identify the same tag. No dates, styles, pair-specific
# distances or category fields are used by the model.
_SPELLINGS="""
Bach, Johann Sebastian|巴赫|巴哈|约翰·塞巴斯蒂安·巴赫|J.S. Bach|Bach
Bach, Johann Christian|J.C. Bach|约翰·克里斯蒂安·巴赫
Bach, Carl Philipp Emanuel|C.P.E. Bach|卡尔·菲利普·埃马努埃尔·巴赫
Haydn|海顿|海頓|约瑟夫·海顿|弗朗茨·约瑟夫·海顿|Joseph Haydn|J. Haydn|F.J. Haydn
Prokofiev|普罗科菲耶夫|普罗科菲也夫|普羅科菲耶夫|普罗柯菲耶夫|Prokofieff|Sergey Prokofiev
Beethoven|贝多芬|貝多芬|路德维希·范·贝多芬|L. van Beethoven|L.v. Beethoven
Mozart|莫扎特|莫札特|沃尔夫冈·阿马德乌斯·莫扎特|W.A. Mozart
Tchaikovsky|柴可夫斯基|柴科夫斯基|Tschaikowsky
Rachmaninoff|拉赫玛尼诺夫|拉赫马尼诺夫|拉赫瑪尼諾夫|拉赫|Rachmaninov|Sergei Rachmaninov
Sibelius|西贝柳斯|西貝柳斯|西贝流士
Wagner|瓦格纳
Brahms|勃拉姆斯|勃拉姆士
Strauss, Richard|理查·施特劳斯|理查德·施特劳斯|R. Strauss
Strauss, Johann, II|小约翰·施特劳斯|Johann Strauss II
Strauss, Johann, Sr.|老约翰·施特劳斯
Mendelssohn|门德尔松|孟德尔颂
Dvorak|德沃夏克|德弗札克
Berlioz|柏辽兹
Ravel|拉威尔
Schubert|舒伯特
Liszt|李斯特|李斯特·费伦茨
Weber|韦伯
Schumann|舒曼|罗伯特·舒曼
Debussy|德彪西
Stravinsky|斯特拉文斯基|斯特拉温斯基
Saint-Saens|圣桑|圣-桑
Rimsky-Korsakov|里姆斯基-科萨科夫|里姆斯基·科萨科夫
Mahler|马勒
Copland|科普兰
Rossini|罗西尼
Bernstein|伯恩斯坦
Handel|亨德尔|Händel|Haendel
Shostakovich|肖斯塔科维奇|萧斯塔科维奇
Gershwin|格什温
Bizet|比才
Bartok|巴托克
Chopin|肖邦|萧邦|蕭邦
Musorgsky|穆索尔斯基|穆索斯基|Mussorgsky
Grieg|格里格
Verdi|威尔第
Franck|弗朗克
Elgar|埃尔加|Edward Elgar
Smetana|斯美塔那
Barber|巴伯
Bruckner|布鲁克纳
Falla|法雅
Bruch|布鲁赫
Dukas|杜卡
Respighi|雷斯庇基
Gluck|格鲁克
Borodin|鲍罗丁
Lalo|拉罗
Vivaldi|维瓦尔第|韦瓦第|韋瓦第
Hindemith|欣德米特
Glinka|格林卡
Puccini|普契尼
Vaughan Williams|沃恩·威廉斯
Britten|布里顿
Gounod|古诺
Kodaly|柯达伊
Schoenberg|勋伯格|Schönberg
Glazunov|格拉祖诺夫
Massenet|马斯涅
Faure|福雷
Webern|韦伯恩
Paganini|帕格尼尼
Albeniz|阿尔贝尼兹
Purcell|珀塞尔|普赛尔
Berg|阿尔班·贝尔格|贝尔格
Khachaturian|哈恰图良
Scriabin|斯克里亚宾
Donizetti|多尼采蒂
Poulenc|普朗克
Offenbach|奥芬巴赫
Nielsen|尼尔森
Ligeti|利盖蒂
Janacek|雅纳切克
Rameau|拉莫
Wieniawski|维尼亚夫斯基
Messiaen|梅西安
Sarasate|萨拉萨蒂
Holst|霍尔斯特
Kreisler|克莱斯勒
Bellini|贝利尼
Corelli|科雷利
Telemann|泰勒曼
Satie|萨蒂
Monteverdi|蒙特威尔第
Couperin|库普兰
Busoni|布索尼
Piazzolla|皮亚佐拉
Scarlatti|斯卡拉蒂|多梅尼科·斯卡拉蒂
Takemitsu|武满彻|武満徹
Lully|吕利
Ysaye|伊萨伊
Tan, Dun|谭盾
Li, Huanzhi|李焕之
Sheng, Bright|盛宗亮
""".strip()


def clean(value):
    return ' '.join(unicodedata.normalize('NFKC',str(value or '')).casefold().split())


def _name(value):
    # Spacing and diacritics vary between English catalogues.
    return ''.join(x for x in unicodedata.normalize('NFKD',clean(value)) if x.isalnum())


@lru_cache(maxsize=1)
def catalog():
    try:
        with np.load(Path(__file__).with_name('repertoire.npz'),allow_pickle=False) as data:
            names=data['names'].tolist()
            table=data['score']
            if table.shape!=(len(names),len(names)) or not np.isfinite(table).all():
                raise ValueError('bad profiles')
    except (OSError,EOFError,BadZipFile,ValueError,KeyError):
        return {},{},np.zeros((0,0))
    full={s:i for i,s in enumerate(names)}
    by_last=defaultdict(list)
    lookup={}
    for i,name in enumerate(names):
        last,_,first=re.sub(r'\s*\[[^\]]+\]','',name).partition(',')
        by_last[last].append(i)
        for who in (name,last+', '+first,first+' '+last):
            lookup[_name(who)]=i
    for row in _SPELLINGS.splitlines():
        key,*variants=row.split('|')
        if key in full:i=full[key]
        elif len(by_last[key])==1:i=by_last[key][0]
        else:continue
        for alias in (key,*variants):lookup[_name(alias)]=i
    keys={i:clean(name) for i,name in enumerate(names)}
    return {alias:keys[i] for alias,i in lookup.items()},{v:k for k,v in keys.items()},table


def canonical(value):
    key=clean(value)
    return catalog()[0].get(_name(key),key)


def _local(sets,postings):
    """Look for tags used in similar contexts across multiple confirmed songs."""
    n=len(sets)
    eligible={k for k,rows in postings.items() if 2<=len(rows)<n}
    contexts=defaultdict(Counter)
    for terms in sets:
        context=sorted(terms & eligible)
        for x,y in combinations(context,2):
            contexts[x][y]+=1
            contexts[y][x]+=1
    # Inverse frequency keeps a ubiquitous tag from drowning out local links.
    # Posting lists accumulate only nonzero cosine products.
    cols=defaultdict(list)
    length=Counter()
    for x,ctx in contexts.items():
        for z,freq in ctx.items():
            v=log1p(freq)*log((n+1)/(len(postings[z])+1))
            cols[z].append((x,v))
            length[x]+=v*v
    products=Counter()
    for col in cols.values():
        if len(col)>300:col=sorted(col,key=lambda p:(-p[1],p[0]))[:300]
        for (x,xv),(y,yv) in combinations(sorted(col),2):
            products[x,y]+=xv*yv
    for (x,y),dot in products.items():
        cosine=min(1.,dot/sqrt(length[x]*length[y]))
        support=min(len(postings[x]),len(postings[y]))
        score=max(0.,cosine-.18)*support/(support+2.)
        if score>.03:yield (x,y),score


def learned(sets,postings):
    """Sorted, symmetric substitute-tag edges. Never edit a track's stored tags."""
    _,index,table=catalog()
    local=dict(_local(sets,postings))
    prior={}
    for x,y in combinations(sorted(postings.keys() & index.keys()),2):
        v=float(table[index[x],index[y]])
        if v>.03:prior[x,y]=v
    ranked=[]
    for x,y in local.keys()|prior.keys():
        p=prior.get((x,y),0.)
        q=local.get((x,y),0.)
        ranked.append((min(.86,p+(1.-p)*q),x,y,p,q))
    # Keep inference sparse when a large library contains many related tags.
    degree=Counter()
    for score,x,y,p,q in sorted(ranked,key=lambda row:(-row[0],row[1],row[2])):
        if min(degree[x],degree[y])>=20:continue
        if postings[x]==postings[y]:continue
        degree[x]+=1
        degree[y]+=1
        yield score,x,y,p,q

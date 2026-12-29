"""Gera os gráficos do perfil a partir da API do GitHub. Só usa a biblioteca padrão.

Uso no workflow:  GITHUB_TOKEN=... GITHUB_LOGIN=... python scripts/graficos.py
"""
import datetime as dt, html, json, math, os, pathlib, sys, urllib.request

SAIDA = pathlib.Path("profile")
MESES = "jan fev mar abr mai jun jul ago set out nov dez".split()
DIAS = "dom seg ter qua qui sex sáb".split()
DIREITA = {"Commits por hora", "Tipos de contribuição", "Commits por repositório"}
TEMAS = {
    "dark": dict(bg="#0b1120", ink="#f2f5ff", mid="#9aa9cd", grid="#1f2b49", zero="#18223c",
                 acc="#ffb454", ramp=["#5a3524", "#a85a2a", "#ea8a3a", "#ffc978"], prev="#6f7fa8",
                 cat=["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b"], outros="#5b6885"),
    "light": dict(bg="#eef2fb", ink="#0f1a38", mid="#51618a", grid="#d3dcef", zero="#dbe3f3",
                  acc="#c2560c", ramp=["#f6c89a", "#ec9a52", "#d06a1c", "#8f3a08"], prev="#8493b8",
                  cat=["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac"], outros="#8e9ab8"),
}

# ---------------------------------------------------------------- dados

def graphql(query, **variaveis):
    pedido = urllib.request.Request(
        "https://api.github.com/graphql",
        json.dumps({"query": query, "variables": variaveis}).encode(),
        {"Authorization": "bearer " + os.environ["GITHUB_TOKEN"], "User-Agent": "perfil"})
    with urllib.request.urlopen(pedido, timeout=60) as r:
        corpo = json.load(r)
    if corpo.get("errors"):
        sys.exit(json.dumps(corpo["errors"], indent=2))
    return corpo["data"]


def recolher(login):
    agora = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    iso = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")
    ha1, ha2 = agora - dt.timedelta(days=365), agora - dt.timedelta(days=730)
    cal = "contributionCalendar{weeks{contributionDays{date contributionCount}}}"
    u = graphql("""query($l:String!,$a:DateTime!,$b:DateTime!,$c:DateTime!){user(login:$l){id
      atual:contributionsCollection(from:$b,to:$c){%s
        totalCommitContributions totalIssueContributions
        totalPullRequestContributions totalPullRequestReviewContributions
        commitContributionsByRepository(maxRepositories:25){repository{name isPrivate} contributions{totalCount}}}
      antes:contributionsCollection(from:$a,to:$b){%s}
      repositories(first:100,ownerAffiliations:OWNER,isFork:false,privacy:PUBLIC){nodes{
        languages(first:10,orderBy:{field:SIZE,direction:DESC}){edges{size node{name}}}}}}}""" % (cal, cal),
        l=login, a=iso(ha2), b=iso(ha1), c=iso(agora))["user"]
    commits = graphql("""query($l:String!,$id:ID!,$s:GitTimestamp!){user(login:$l){
      repositories(first:30,ownerAffiliations:OWNER,isFork:false,privacy:PUBLIC,
        orderBy:{field:PUSHED_AT,direction:DESC}){nodes{defaultBranchRef{target{... on Commit{
          history(first:100,since:$s,author:{id:$id}){nodes{author{date}}}}}}}}}}""",
        l=login, id=u["id"], s=iso(ha1))["user"]
    dias = lambda c: [(d["date"], d["contributionCount"])
                      for w in c["contributionCalendar"]["weeks"] for d in w["contributionDays"]]
    linguas = {}
    for r in u["repositories"]["nodes"]:
        for e in r["languages"]["edges"]:
            linguas[e["node"]["name"]] = linguas.get(e["node"]["name"], 0) + e["size"]
    horas = [[0] * 24 for _ in range(7)]
    for r in commits["repositories"]["nodes"]:
        alvo = (r["defaultBranchRef"] or {}).get("target") or {}
        for n in alvo.get("history", {}).get("nodes", []):
            # a data do autor traz o fuso em que o commit foi feito
            d = dt.datetime.fromisoformat(n["author"]["date"].replace("Z", "+00:00"))
            horas[(d.weekday() + 1) % 7][d.hour] += 1
    a = u["atual"]
    return dict(dias=dias(a), antes=dias(u["antes"]), linguas=linguas, horas=horas,
        tipos=[("Commits", a["totalCommitContributions"]), ("Pull requests", a["totalPullRequestContributions"]),
               ("Revisões", a["totalPullRequestReviewContributions"]), ("Issues", a["totalIssueContributions"])],
        repos=[(r["repository"]["name"], r["contributions"]["totalCount"])
               for r in a["commitContributionsByRepository"] if not r["repository"]["isPrivate"]])

# ---------------------------------------------------------------- desenho

esc = html.escape
num = lambda n: f"{n:,}".replace(",", " ")
def pct(v):
    return f"{v:.0f}%" if v >= 10 else f"{v:.1f}%".replace(".", ",")
def data_curta(iso):
    d = dt.date.fromisoformat(iso)
    return f"{d.day} {MESES[d.month - 1]}"
def mistura(a, b, t):
    p = lambda c: [int(c[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(p(a), p(b)))
def rampa(t, c):
    r = c["ramp"]; x = max(0, min(1, t)) * (len(r) - 1); i = min(int(x), len(r) - 2)
    return mistura(r[i], r[i + 1], x - i)
def topo(v):
    """Arredonda o máximo do eixo para um valor limpo e divisível por dois."""
    v = max(v, 2); b = 10 ** math.floor(math.log10(v))
    return next(int(math.ceil(m * b)) for m in (1, 2, 4, 6, 8, 10) if m * b >= v and int(math.ceil(m * b)) % 2 == 0 or m == 10)

class Tela:
    def __init__(s, w, h, c, titulo, resumo, mostrar=True):
        s.w, s.h, s.c = w, h, c
        # os cartões de meia largura levam a margem dentro da imagem, para encostarem no README
        caixa = f"0 0 {w} {h + 6}" if w > 480 else f"{-5 if titulo in DIREITA else 0} 0 485 {h + 5}"
        s.o = [f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="{caixa}" role="img" aria-label="{esc(titulo)}. {esc(resumo)}">
<style>
text{{font-family:-apple-system,"Segoe UI","Helvetica Neue",Arial,"Liberation Sans",sans-serif;paint-order:stroke;stroke:{c["bg"]};stroke-width:4px;stroke-linejoin:round}}
.s{{animation:s .7s cubic-bezier(.2,.7,.2,1) both}}@keyframes s{{from{{opacity:0;transform:translateY(26px)}}}}
.v{{transform-box:fill-box;transform-origin:50% 100%;animation:v .8s cubic-bezier(.2,.7,.2,1) both}}@keyframes v{{from{{transform:scaleY(0)}}}}
.x{{transform-box:fill-box;transform-origin:0 50%;animation:x .8s cubic-bezier(.2,.7,.2,1) both}}@keyframes x{{from{{transform:scaleX(0)}}}}
.z{{transform-box:fill-box;transform-origin:50% 50%;animation:z .6s cubic-bezier(.2,.7,.2,1) both}}@keyframes z{{from{{transform:scale(0)}}}}
.l{{stroke-dasharray:1;animation:l 1.8s ease-out both}}@keyframes l{{from{{stroke-dashoffset:1}}}}
@media(prefers-reduced-motion:reduce){{*{{animation:none!important}}}}
</style>
<rect width="{w}" height="{h}" rx="12" fill="{c["bg"]}"/>''']
        if mostrar: s.t(24, 36, titulo, 17, c["ink"], 600)
    def a(s, x): s.o.append(x)
    def t(s, x, y, v, tam=13, cor=None, peso=400, ancora="start"):
        s.a(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{tam}" font-weight="{peso}" fill="{cor or s.c["mid"]}" text-anchor="{ancora}">{esc(str(v))}</text>')
    def linha(s, x1, y1, x2, y2):
        s.a(f'<path d="M{x1:.1f} {y1:.1f}L{x2:.1f} {y2:.1f}" stroke="{s.c["grid"]}"/>')
    def vazio(s): s.t(s.w / 2, s.h / 2 + 8, "Ainda sem dados públicos", 14, ancora="middle")
    def fim(s): return "\n".join(s.o) + "\n</svg>\n"


def cidade(d, c):
    dias = d["dias"]; ns = [n for _, n in dias]; total = sum(ns); mx = max(ns + [1])
    maior = seq = 0
    for n in ns: seq = seq + 1 if n else 0; maior = max(maior, seq)
    atual = 0
    for n in reversed(ns[:-1] if ns and ns[-1] == 0 else ns):
        if not n: break
        atual += 1
    s = Tela(980, 500, c, "Contribuições no último ano", f"{total} contribuições, maior sequência {maior} dias", False)
    tw, th, ox, oy = 15.2, 5.9, 122, 112
    inicio = (dt.date.fromisoformat(dias[0][0]).weekday() + 1) % 7 if dias else 0
    semanas = {}
    for i, (_, n) in enumerate(dias):
        semanas.setdefault((i + inicio) // 7, []).append(((i + inicio) % 7, n))
    for w, col in semanas.items():
        s.a(f'<g class="s" style="animation-delay:{w * 22}ms">')
        for q, n in col:
            t = math.sqrt(n / mx); h = 3 + 84 * t if n else 2
            cor = rampa(t, c) if n else c["zero"]
            x, y = ox + (w - q) * tw, oy + (w + q) * th - h; a, b = tw * .9, th * .9
            s.a(f'<path fill="{mistura(cor, "#000000", .38 if n else .15)}" d="M{x-a:.1f} {y:.1f}l{a:.1f} {b:.1f}v{h:.1f}l-{a:.1f}-{b:.1f}z"/>'
                f'<path fill="{mistura(cor, "#000000", .2 if n else .07)}" d="M{x+a:.1f} {y:.1f}l-{a:.1f} {b:.1f}v{h:.1f}l{a:.1f}-{b:.1f}z"/>'
                f'<path fill="{cor}" d="M{x:.1f} {y-b:.1f}l{a:.1f} {b:.1f}l-{a:.1f} {b:.1f}l-{a:.1f}-{b:.1f}z"/>')
        s.a("</g>")
    s.t(948, 82, num(total), 62, c["ink"], 700, "end")
    s.t(948, 110, "contribuições no último ano", 16, ancora="end")
    melhor = max(dias, key=lambda p: p[1]) if dias else ("2000-01-01", 0)
    un = lambda n: f"{n} dia" + ("" if n == 1 else "s")
    for i, (v, r) in enumerate([(un(atual), "sequência atual"), (un(maior), "maior sequência"),
                                (num(melhor[1]), "melhor dia, " + data_curta(melhor[0]))]):
        s.t(32 + i * 136, 436, v, 25, c["ink"], 700); s.t(32 + i * 136, 460, r, 13)
    return s.fim()


def linguagens(d, c):
    itens = sorted(d["linguas"].items(), key=lambda p: -p[1]); total = sum(v for _, v in itens)
    s = Tela(480, 300, c, "Linguagens", ", ".join(n for n, _ in itens[:5]))
    if not total: s.vazio(); return s.fim()
    partes = [(n, v, c["cat"][i]) for i, (n, v) in enumerate(itens[:5])]
    if itens[5:]: partes.append(("Outras", sum(v for _, v in itens[5:]), c["outros"]))
    r, cx, cy, g = 78, 126, 170, 0.0; per = 2 * math.pi * r
    s.a('<g class="z">')
    for n, v, cor in partes:
        f = v / total * per; visivel = max(f - (3 if len(partes) > 1 else 0), .8)
        s.a(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{cor}" stroke-width="30" stroke-dasharray="{visivel:.2f} {per - visivel:.2f}" stroke-dashoffset="{-g:.2f}" transform="rotate(-90 {cx} {cy})"/>')
        g += f
    s.a("</g>")
    s.t(cx, cy + 2, len(itens), 34, c["ink"], 700, "middle"); s.t(cx, cy + 22, "linguagens" if len(itens) > 1 else "linguagem", 13, ancora="middle")
    y = cy - (len(partes) - 1) * 15 + 5
    for n, v, cor in partes:
        s.a(f'<rect x="258" y="{y - 11:.1f}" width="12" height="12" rx="3" fill="{cor}"/>')
        s.t(280, y, n, 15, c["ink"]); s.t(452, y, pct(100 * v / total), 15, ancora="end"); y += 30
    return s.fim()


def relogio(d, c):
    hs = [sum(l[h] for l in d["horas"]) for h in range(24)]; mx = max(hs)
    s = Tela(480, 300, c, "Commits por hora", f"pico às {hs.index(mx)}h")
    if not mx: s.vazio(); return s.fim()
    cx, cy, r0, r1 = 170, 170, 34, 98
    for r in (r0, (r0 + r1) / 2, r1): s.a(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{c["grid"]}"/>')
    for h, n in enumerate(hs):
        if not n: continue
        r = r0 + (r1 - r0) * n / mx; a0, a1 = [math.radians(h * 15 - 90 + k) for k in (1.2, 13.8)]
        P = lambda R, a: f"{cx + R * math.cos(a):.1f} {cy + R * math.sin(a):.1f}"
        s.a(f'<path fill="{c["acc"] if n == mx else rampa(.25 + .4 * n / mx, c)}" class="s" style="animation-delay:{h * 35}ms" d="M{P(r0, a0)}L{P(r, a0)}A{r:.1f} {r:.1f} 0 0 1 {P(r, a1)}L{P(r0, a1)}A{r0} {r0} 0 0 0 {P(r0, a0)}z"/>')
    for v, x, y, an in (("0h", cx, cy - r1 - 7, "middle"), ("6h", cx + r1 + 8, cy + 5, "start"), ("12h", cx, cy + r1 + 18, "middle"), ("18h", cx - r1 - 8, cy + 5, "end")):
        s.t(x, y, v, 13, ancora=an)
    tot = sum(hs); p = hs.index(mx)
    s.t(336, 146, f"{p}h", 40, c["ink"], 700); s.t(336, 168, "hora de pico", 14)
    s.t(336, 212, pct(100 * sum(hs[h] for h in (*range(20, 24), *range(0, 6))) / tot), 25, c["ink"], 700); s.t(336, 232, "entre 20h e 6h", 14)
    return s.fim()


def eixo(s, mx, x0, x1, y0, y1):
    for f in (0, .5, 1):
        y = y0 + (y1 - y0) * f; s.linha(x0, y, x1, y); s.t(x0 - 8, y + 4, num(round(mx * f)), 13, ancora="end")


def semanal(d, c):
    dias = d["dias"]; n0 = len(dias) % 7
    sem = [(dias[i][0], sum(n for _, n in dias[i:i + 7])) for i in range(n0, len(dias), 7)]
    s = Tela(980, 290, c, "Ritmo semanal", "contribuições por semana")
    if not any(v for _, v in sem): s.vazio(); return s.fim()
    mx = topo(max(v for _, v in sem)); x0, x1, y0, y1 = 62, 948, 240, 76
    eixo(s, mx, x0, x1, y0, y1)
    X = lambda i: x0 + (x1 - x0) * i / max(1, len(sem) - 1); Y = lambda v: y0 + (y1 - y0) * v / mx
    ps = [(X(i), Y(v)) for i, (_, v) in enumerate(sem)]
    cam = "M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in ps)
    s.a(f'<linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop stop-color="{c["acc"]}" stop-opacity=".42"/><stop offset="1" stop-color="{c["acc"]}" stop-opacity=".03"/></linearGradient>')
    s.a(f'<path class="v" fill="url(#g)" d="{cam}L{x1} {y0}L{x0} {y0}z"/><path class="l" pathLength="1" d="{cam}" fill="none" stroke="{c["acc"]}" stroke-width="2.5" stroke-linejoin="round"/>')
    ant = None
    for i, (q, _) in enumerate(sem):
        m = int(q[5:7])
        if m != ant and ant is not None and i < len(sem) - 1: s.t(X(i), 264, MESES[m - 1], 13, ancora="middle")
        ant = m
    k = max(range(len(sem)), key=lambda i: sem[i][1]); x, y = ps[k]
    s.a(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5.5" fill="{c["acc"]}" stroke="{c["bg"]}" stroke-width="2"/>')
    s.t(min(max(x, 130), 880), y - 13, f"{num(sem[k][1])} na semana de {data_curta(sem[k][0])}", 14, c["ink"], 600, "middle")
    return s.fim()


def dias_semana(d, c):
    v = [0] * 7
    for q, n in d["dias"]: v[(dt.date.fromisoformat(q).weekday() + 1) % 7] += n
    v = v[1:] + v[:1]; nomes = DIAS[1:] + DIAS[:1]
    s = Tela(480, 300, c, "Contribuições por dia da semana", ", ".join(f"{a} {b}" for a, b in zip(nomes, v)))
    if not any(v): s.vazio(); return s.fim()
    mx = max(v); s.linha(28, 250, 452, 250)
    for i, n in enumerate(v):
        x = 28 + 424 * (i + .5) / 7; h = 158 * n / mx
        if n:
            r = min(4, h); s.a(f'<path class="v" style="animation-delay:{i * 60}ms" fill="{c["acc"] if n == mx else rampa(.35, c)}" d="M{x-17:.1f} 250v{-(h-r):.1f}q0-{r} {r}-{r}h{34-2*r}q{r} 0 {r} {r}v{h-r:.1f}z"/>')
        s.t(x, 250 - h - 9, num(n), 14, c["ink"], 600, "middle"); s.t(x, 274, nomes[i], 14, ancora="middle")
    return s.fim()


def barras(titulo, itens, c):
    s = Tela(480, 300, c, titulo, ", ".join(f"{a} {b}" for a, b in itens))
    if not any(n for _, n in itens): s.vazio(); return s.fim()
    mx = max(n for _, n in itens); passo = min(54, 224 / len(itens))
    for i, (nome, n) in enumerate(itens):
        y = 78 + i * passo; w = 424 * n / mx
        s.t(28, y, nome if len(nome) < 38 else nome[:36] + "…", 14, c["ink"]); s.t(452, y, num(n), 14, c["mid"], 600, "end")
        s.a(f'<rect x="28" y="{y + 9:.1f}" width="424" height="9" rx="4.5" fill="{c["zero"]}"/>')
        if n: s.a(f'<rect class="x" style="animation-delay:{i * 90}ms" x="28" y="{y + 9:.1f}" width="{max(w, 9):.1f}" height="9" rx="4.5" fill="{c["acc"] if n == mx else rampa(.5, c)}"/>')
    return s.fim()


def cartao(d, c):
    H = d["horas"][1:] + d["horas"][:1]; nomes = DIAS[1:] + DIAS[:1]; mx = max(map(max, H))
    s = Tela(980, 350, c, "Mapa de commits por dia e hora", "tamanho e cor indicam o número de commits")
    if not mx: s.vazio(); return s.fim()
    for i, l in enumerate(H):
        y = 80 + i * 35; s.t(66, y + 5, nomes[i], 14, ancora="end"); s.linha(84, y, 952, y)
        for h, n in enumerate(l):
            x = 102 + h * 36.2
            if n: s.a(f'<circle class="z" style="animation-delay:{(h + i) * 25}ms" cx="{x:.1f}" cy="{y}" r="{3 + 12.5 * math.sqrt(n / mx):.1f}" fill="{rampa(math.sqrt(n / mx), c)}"/>')
    for h in range(0, 24, 3): s.t(102 + h * 36.2, 328, f"{h}h", 14, ancora="middle")
    return s.fim()


def acumulado(d, c):
    def soma(l):
        t, o = 0, []
        for _, n in l: t += n; o.append(t)
        return o
    a, b = soma(d["dias"]), soma(d["antes"])
    s = Tela(480, 300, c, "Acumulado, ano contra ano", "contribuições acumuladas")
    if not (a and b and (a[-1] or b[-1])): s.vazio(); return s.fim()
    mx = topo(max(a[-1], b[-1])); x0, x1, y0, y1 = 62, 448, 254, 100
    eixo(s, mx, x0, x1, y0, y1)
    for l, cor, k in ((b, c["prev"], 2), (a, c["acc"], 3)):
        s.a(f'<path class="l" pathLength="1" fill="none" stroke="{cor}" stroke-width="{k}" stroke-linejoin="round" d="M' + "L".join(f"{x0 + (x1 - x0) * i / max(1, len(l) - 1):.1f} {y0 + (y1 - y0) * v / mx:.1f}" for i, v in enumerate(l)) + '"/>')
    for x, cor, nome, v in ((28, c["acc"], "Último ano", a[-1]), (222, c["prev"], "Ano anterior", b[-1])):
        s.a(f'<rect x="{x}" y="61" width="16" height="4" rx="2" fill="{cor}"/>'); s.t(x + 24, 68, f"{nome}: {num(v)}", 14, c["ink"])
    s.t(x0, 278, "há 12 meses", 13); s.t(x1, 278, "hoje", 13, ancora="end")
    return s.fim()


def desenhar(d):
    SAIDA.mkdir(exist_ok=True)
    for tema, c in TEMAS.items():
        for nome, svg in dict(
            cidade=cidade(d, c), linguagens=linguagens(d, c), horas=relogio(d, c), semanal=semanal(d, c),
            dias=dias_semana(d, c), tipos=barras("Tipos de contribuição", d["tipos"], c), mapa=cartao(d, c),
            acumulado=acumulado(d, c), repos=barras("Commits por repositório", d["repos"][:4], c)).items():
            (SAIDA / f"{nome}-{tema}.svg").write_text(svg, encoding="utf-8")


if __name__ == "__main__":
    desenhar(recolher(os.environ["GITHUB_LOGIN"]))

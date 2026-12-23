"""Vérifie ce journal, puis compte les points. Rien à installer : Python 3.9 ou plus récent, et Git.

  python verifier.py                                         rien n'a été changé ? tout était en ligne à temps ?
  python verifier.py --github PROPRIETAIRE/DEPOT             pareil, avec l'heure de GitHub au lieu de la date des commits
  python verifier.py --github PROPRIETAIRE/DEPOT --ecrire    réécrit SCORES.md à partir des résultats, avant le commit

La date d'un commit est écrite par son auteur, donc elle peut mentir. L'heure d'une mise en ligne (un « push ») est notée par GitHub :
c'est elle qui fait foi. Tout est lu dans l'histoire de Git, jamais dans le dossier. Les règles sont dans REGLES.md.
"""
import sys

if __name__ == "__main__" and not sys.flags.isolated:
    del sys.path[0]                                                    # un « csv.py » posé dans ce dossier ne remplace pas celui de Python

import argparse
import csv
import hashlib
import io
import json
import math
import os
import random
import re
import subprocess
import time
import unicodedata
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

RACINE = Path(__file__).resolve().parent
NOM = r"20\d\d-\d\d-\d\d_\d\dh\d\d_utc"                                  # l'heure à laquelle le fichier a été écrit
PREDICTIONS = re.compile(rf"predictions/{NOM}\.csv", re.ASCII)
RESULTATS = re.compile(r"resultats/(20\d\d-\d\d-\d\d)\.csv", re.ASCII)
JOURNAL, TOTAUX = "predictions/journal.csv", "resultats/cotes.csv"     # ces deux-là gagnent des lignes, sans changer les anciennes
SCELLES = re.compile(rf"(predictions|comparaisons)/{NOM}\.csv|predictions/{NOM}\.md|{re.escape(JOURNAL)}", re.ASCII)      # jamais changés
LIBRES = ("README.md", "SCORES.md", "LICENSE", ".gitignore")           # ceux-là peuvent changer sans qu'on le dise
RANGEMENT = {*LIBRES, ".gitattributes", ".github", "REGLES.md", "comparaisons", "predictions", "resultats", "test_verifier.py", "verifier.py"}
BRANCHE = "refs/heads/main"                                            # la seule qui compte : une autre branche se cache facilement
REGLES_FIGEES = datetime(2027, 1, 15, 12, tzinfo=timezone.utc)         # la limite du premier gala
OFFICIEL, OBJECTIF, COMBATS_MIN = 0.65, 0.70, 100                      # le test officiel (règle 4)
MANIERES, ROUNDS = ("ko", "soum", "dec", "autre"), ("R1", "R2", "R3", "R4", "R5", "limite")
FINS = (("manière", MANIERES), ("round", ROUNDS))
COLONNES = ["date", "A", "B", "gagnant", "maniere", "round"]           # de resultats/AAAA-MM-JJ.csv
PAS_COMPTES = ("annulé", "reporté", "nul", "sans décision")            # à écrire à la place du gagnant
MOTS_PERMIS = f"gagnant : un des deux noms, ou {', '.join(PAS_COMPTES)} ; maniere : {', '.join(MANIERES)} ; round : R1 à R5, ou limite avec dec"
COTES = ["date", "combats", "sans_cote", "bons_cotes", "logloss_cotes", "bons_cotes_65"]           # de TOTAUX
GALAS_MIN = 20                                                         # avant, la marge d'un écart de log loss est trop étroite
JAMAIS = datetime.max.replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------- l'histoire du dépôt

def git(racine, *args, entree: bytes = None) -> bytes:
    return subprocess.run(["git", "-C", str(racine), *args], check=True, capture_output=True, input=entree).stdout


def contenu(racine, blob: str) -> bytes:
    return git(racine, "cat-file", "blob", blob)


def lire_csv(octets: bytes) -> list:
    lecteur = csv.DictReader(io.StringIO(octets.decode("utf-8"), newline=""), restval="")
    if len(set(lecteur.fieldnames or [])) != len(lecteur.fieldnames or []):
        raise ValueError("deux colonnes du même nom")                  # l'œil lirait la première, et Python la dernière
    return list(lecteur)


def commits(racine) -> list:
    """Du plus vieux au plus récent : (commit, parents, date écrite dedans)."""
    if git(racine, "rev-parse", "--is-shallow-repository").strip() == b"true":
        raise SystemExit("Il manque des commits. Fais d'abord : git fetch --unshallow")
    lignes = git(racine, "rev-list", "--topo-order", "--reverse", "--timestamp", "--parents", "HEAD").decode().splitlines()
    return [(c, parents, datetime.fromtimestamp(int(t), timezone.utc)) for t, c, *parents in (x.split() for x in lignes)]


def arbre(racine, commit: str) -> dict:
    """{chemin: empreinte Git du contenu}, pour tout le dépôt. Un lien ou un sous-module n'a pas de contenu à lui : « lien »."""
    lignes = (x.split("\t", 1) for x in git(racine, "ls-tree", "-r", "-z", commit).decode().split("\0") if x)
    return {chemin: infos.split()[2] if infos.startswith("100") else "lien" for infos, chemin in lignes}


def relire(racine, liste, quand, aujourdhui) -> tuple:
    """Compare chaque commit à ses parents : ({fichier: (première heure en ligne, contenu)}, problèmes, à savoir)."""
    arbres, premiers, problemes, a_savoir, liens = {}, {}, [], [], set()
    gelees = [arbre(racine, c).get("REGLES.md") for c in sorted((c for c, *_ in liste if quand(c) <= REGLES_FIGEES), key=quand)[-1:]]
    for c, parents, _ in liste:
        ici = arbres[c] = arbre(racine, c)
        liens |= {x for x, blob in ici.items() if blob == "lien"}
        for p in parents:
            for chemin, blob in arbres[p].items():
                neuf = ici.get(chemin)
                if neuf == blob or chemin in LIBRES or (chemin in (JOURNAL, TOTAUX) and "lien" not in (blob, neuf or "lien")
                                                        and contenu(racine, neuf).startswith(contenu(racine, blob))):
                    continue
                phrase = f"{chemin} {'changé' if neuf else 'effacé'} par le commit {c[:10]}, {le(quand(c))}"
                grave = SCELLES.fullmatch(chemin) or (chemin == "REGLES.md" and min(quand(c), aujourdhui) > REGLES_FIGEES and neuf not in gelees)
                (problemes if grave else a_savoir).append(phrase)
        for chemin, blob in ici.items():                               # la même copie peut revenir par une fusion : la première heure compte
            if blob != "lien" and (chemin not in premiers or quand(c) < premiers[chemin][0]):
                premiers[chemin] = (quand(c), blob)
    return premiers, problemes + [f"{x} : un lien ou un sous-module, qui peut changer sans que ça se voie ici" for x in sorted(liens)], a_savoir


def activite(depot: str) -> list:
    """Les mises en ligne, telles que GitHub les a notées."""
    url, toutes = f"https://api.github.com/repos/{depot}/activity?per_page=100&direction=asc", []
    while url:
        demande = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
        if os.environ.get("GITHUB_TOKEN"):
            demande.add_header("Authorization", f"Bearer {os.environ['GITHUB_TOKEN']}")
        with urllib.request.urlopen(demande, timeout=60) as reponse:
            toutes += json.load(reponse)
            url = next((x.split(">")[0].strip(" <") for x in reponse.headers.get("Link", "").split(",") if 'rel="next"' in x), None)
    return sorted((a for a in toutes if a["ref"] == BRANCHE), key=lambda a: a["timestamp"])


def attendre(depot: str, tete: str) -> list:
    """L'activité de main, une fois que GitHub y a noté le commit `tete` en dernier : il lui faut parfois quelques secondes."""
    for essai in range(10):
        time.sleep(6 * (essai > 0))
        try:
            activites = activite(depot)
        except OSError as erreur:
            if getattr(erreur, "code", 0) < 500:                       # un refus net : réessayer ne sert à rien
                sys.exit(f"GitHub ne répond pas ({erreur}). Rien n'est vérifié.")
            continue
        if not tete or (activites and activites[-1]["after"] == tete):
            return activites
    sys.exit("Cette copie n'est pas la dernière version de la branche main sur GitHub. Rien n'est vérifié.\n"
             "Si tu viens de copier le dépôt : git checkout main, puis git pull. Si c'est ton dépôt : git push, puis attends une minute.")


def heures_github(racine, activites: list) -> dict:
    """{commit: la première fois que GitHub l'a reçu sur main}."""
    heures = {}
    for a in activites:
        r = subprocess.run(["git", "-C", str(racine), "rev-list", a["after"]], capture_output=True)      # échoue si effacé depuis
        for c in r.stdout.decode().split() if r.returncode == 0 else []:
            heures.setdefault(c, datetime.fromisoformat(a["timestamp"].replace("Z", "+00:00")))
    return heures


# ---------------------------------------------------------------- quelles prédictions comptent

def limite(date: str) -> datetime:
    """La veille du gala, à midi, heure UTC : avant le premier combat, peu importe le fuseau horaire."""
    return datetime.fromisoformat(date).replace(tzinfo=timezone.utc) - timedelta(hours=12)


def combat(r: dict) -> tuple:
    """Ce qui identifie un combat : la date du gala et les deux noms."""
    return (r["date"], *sorted([r["A"], r["B"]]))


def cle(nom: str) -> str:
    """Les lettres d'un nom, sans accents et sans ordre : « José Un » et « Un Jose » sont la même personne."""
    return "".join(sorted(x for x in unicodedata.normalize("NFKD", nom).casefold() if x.isalnum()))


def soir(r: dict) -> set:
    return {(cle(r["A"]), r["date"]), (cle(r["B"]), r["date"])}


def soirs_proches(r: dict) -> set:
    """Les deux combattants, à trois jours près : personne ne se bat deux fois en si peu de temps, donc c'est le même combat."""
    jours = [f"{datetime.fromisoformat(r['date']) + timedelta(days=j):%Y-%m-%d}" for j in range(-3, 4)]
    return {(nom, jour) for nom, _ in soir(r) for jour in jours}


def possible(r: dict) -> bool:
    """Une vraie date, de vraies chances (entre 0 et 1, une somme de 1), et un choix et une confiance qui viennent de p_m2."""
    try:
        chances = [[float(r[f"{quoi}|{k}"]) for k in issues] for quoi, issues in FINS]
        seules = [float(r[k]) for k in ("p_m2", "p_elo", "p_m1") if k in r]
        bon = f"{datetime.fromisoformat(r['date']):%Y-%m-%d}" == r["date"] and r["A"] != r["B"] and all(abs(math.fsum(g) - 1) < 0.001 for g in chances)
        if "p_m2" in r:
            p = seules[0]
            bon &= r["choix"] in [r["A"]] * (p >= 0.5) + [r["B"]] * (p <= 0.5) and abs(float(r["confiance"]) - max(p, 1 - p)) < 0.0002
        return bon and all(0 <= x <= 1 for g in (*chances, seules) for x in g)
    except (KeyError, ValueError):
        return False


def lire_chances(racine, premiers) -> tuple:
    """({fichier: {combat: ligne}} pour predictions/ et comparaisons/, problèmes)."""
    fichiers, problemes = {}, []
    for chemin in sorted(x for x in premiers if SCELLES.fullmatch(x) and x.endswith(".csv") and x != JOURNAL):
        try:
            lignes = lire_csv(contenu(racine, premiers[chemin][1]))
        except (ValueError, csv.Error) as erreur:
            lignes, problemes = [], [*problemes, f"{chemin} : illisible ({erreur})"]
        fichiers[chemin], vus = {}, set()
        for r in lignes:
            if not possible(r) or soir(r) & vus:
                problemes.append(f"{chemin} : ligne impossible ou combattant prédit deux fois à trois jours près, {','.join(map(str, r.values()))[:120]}")
                continue
            fichiers[chemin][combat(r)] = r
            vus |= soirs_proches(r)
    return fichiers, problemes


def officielles(premiers, fichiers) -> tuple:
    """La règle 2 : pour chaque gala, un seul fichier compte, le dernier en ligne avant la limite.
    ({combat: prédiction}, ce que chaque fichier a donné)"""
    comptent, a_savoir = {}, []
    for moment, chemin in sorted((premiers[x][0], x) for x in fichiers if PREDICTIONS.fullmatch(x)):
        nom = chemin.split("/")[1]
        simples, publiees = fichiers.get(f"comparaisons/{nom}", {}), premiers.get(f"comparaisons/{nom}", (JAMAIS,))[0]
        a_temps = {i: {**p, "fichier": nom, "simple": simples.get(i) if publiees <= limite(p["date"]) else None}
                   for i, p in fichiers[chemin].items() if moment <= limite(p["date"])}
        retires = Counter(p["date"] for i, p in comptent.items() if limite(p["date"]) >= moment and i not in a_temps)
        comptent = {**{i: p for i, p in comptent.items() if limite(p["date"]) < moment}, **a_temps}
        a_savoir.append(f"{nom} : {le(moment)}, à temps pour {len(a_temps)} combats sur {len(fichiers[chemin])}"
                        + " (TROP TARD pour les autres : pas comptés)" * (len(a_temps) < len(fichiers[chemin]))
                        + ". Pas de comparaisons/ à temps" * any(p["simple"] is None for p in a_temps.values())
                        + f". Combats prédits avant, et plus maintenant : {', '.join(f'{n} le {d}' for d, n in sorted(retires.items()))}" * bool(retires))
    vus = set()
    for i, p in sorted(comptent.items()):                              # un gala déplacé après sa limite, ou un nom écrit de deux façons
        if soir(p) & vus:
            a_savoir.append(f"{p['A']} contre {p['B']}, {p['date']} : un des deux est déjà prédit à trois jours près. Seul le fichier le plus "
                            "récent compte : l'autre date est écrite « reporté » (règle 2)")
        vus |= soirs_proches(p)
    return comptent, a_savoir


def verifier_empreintes(racine, premiers) -> list:
    """Chaque CSV est dans journal.csv, avec la bonne empreinte SHA-256, et le programme n'a pas changé (règle 7)."""
    try:
        lignes = lire_csv(contenu(racine, arbre(racine, "HEAD")[JOURNAL]))
        attendus = {f"predictions/{r['fichier']}": r["sha256"] for r in lignes}
        autres = [f"{r['fichier']} : fait par un autre programme que le premier fichier" for r in lignes if r["programme"] != lignes[0]["programme"]]
    except (KeyError, ValueError, csv.Error, subprocess.CalledProcessError):
        return [f"{JOURNAL} n'est pas dans Git, ou illisible"]
    recus = {x: hashlib.sha256(contenu(racine, blob)).hexdigest() for x, (_, blob) in premiers.items() if PREDICTIONS.fullmatch(x)}
    return autres + [f"{x} : absent de {JOURNAL}, absent de Git ou empreinte différente"
                     for x in sorted(attendus.keys() | recus.keys()) if attendus.get(x) != recus.get(x)]


def verifier_versions_a_lire(racine, premiers, fichiers) -> list:
    """Chaque .md montre les mêmes choix que son .csv, contre les mêmes adversaires, avec la même confiance."""
    problemes = []
    for chemin in sorted(x for x in premiers if SCELLES.fullmatch(x) and x.endswith(".md")):
        attendues = sorted((p["choix"], p["B"] if p["choix"] == p["A"] else p["A"], 100 * float(p["confiance"]))
                           for p in fichiers.get(f"{chemin[:-3]}.csv", {}).values())
        try:
            cases = [ligne.split("|") for ligne in contenu(racine, premiers[chemin][1]).decode().splitlines() if "| **" in ligne]
            lues = sorted((choix.strip(" *"), contre.strip(), float(confiance.replace("%", ""))) for _, _, choix, contre, confiance, *_ in cases)
        except ValueError:
            lues = []
        if not lues or len(lues) != len(attendues) or any(x[:2] != y[:2] or abs(x[2] - y[2]) > 0.51 for x, y in zip(lues, attendues)):
            problemes.append(f"{chemin} : ne dit pas la même chose que son .csv")
    return problemes


# ---------------------------------------------------------------- les résultats

def lire_resultats(fichiers: dict, predictions: dict, aujourdhui: datetime) -> tuple:
    """({combat: résultat}, problèmes). Un combat prédit sans résultat une semaine après est un problème : rien n'est oublié en silence."""
    resultats, problemes, vus = {}, [], set()
    for chemin, date in sorted((x, RESULTATS.fullmatch(x)[1]) for x in fichiers if RESULTATS.fullmatch(x)):
        try:
            lignes = lire_csv(fichiers[chemin])
            datetime.fromisoformat(date)
        except (ValueError, csv.Error) as erreur:
            problemes.append(f"{chemin} : illisible ({erreur})")
            continue
        if any(list(r) != COLONNES for r in lignes):
            problemes.append(f"{chemin} : les colonnes doivent être {','.join(COLONNES)}, avec des virgules")
            continue
        for r in lignes:
            fini = r["gagnant"] in (r["A"], r["B"])
            fin_connue = r["maniere"] in MANIERES and r["round"] in ROUNDS and (r["maniere"] == "dec") == (r["round"] == "limite")
            deja = fini and soir(r) & vus
            mots = fin_connue if fini else r["gagnant"] in PAS_COMPTES
            if r["date"] != date or combat(r) in resultats or deja or not mots:
                raison = "mauvaise date, ou combattant déjà vu à trois jours près" if mots else MOTS_PERMIS
                problemes.append(f"{chemin} : ligne invalide, {','.join(r.values())} ({raison})")
                continue
            resultats[combat(r)] = r
            vus |= soirs_proches(r) if fini else set()
    du = max([f"{aujourdhui - timedelta(days=7):%Y-%m-%d}"] + [r["date"] for r in resultats.values() if r["gagnant"] not in PAS_COMPTES])
    du = min(du, "2027-12-31")                                         # le dernier fichier de 2027 parle déjà de janvier 2028
    return resultats, problemes + [f"résultat manquant : {p['A']} contre {p['B']}, {p['date']}"
                                   for i, p in sorted(predictions.items()) if p["date"] <= du and i not in resultats]


def lire_cotes(octets: bytes, juges: list) -> tuple:
    """({gala: les totaux du favori des cotes et les nôtres sur les mêmes combats}, problèmes). Leur source ne permet pas de recopier les
    cotes : cotes.csv donne seulement des totaux, `combats` (ceux qui ont une cote) et `sans_cote` (un nom par autre combat, séparés par « ; »)."""
    galas, problemes = {}, []
    try:
        lignes = lire_csv(octets)
    except (ValueError, csv.Error) as erreur:
        return {}, [f"{TOTAUX} : illisible ({erreur})"]
    for r in lignes:
        try:
            date, sans = r["date"], {x.strip() for x in r["sans_cote"].split(";")} - {""}
            n, bons, perdu, bons_surs = (float(r[k]) for k in COTES if k not in ("date", "sans_cote"))
        except (KeyError, ValueError):
            date, sans, n, bons, perdu, bons_surs = "", {"illisible"}, 0, 0, 0, 0
        ici = [j for j in juges if j["date"] == date]
        avec = [j for j in ici if not j["noms"] & sans]
        surs = [j for j in avec if j["confiance"] >= OFFICIEL]
        if date in galas or len(avec) != n or len(ici) - n != len(sans) or not (0 <= bons <= n and 0 <= bons_surs <= len(surs)
                                                                                and 0 <= perdu <= perte(0) * n):
            problemes.append(f"{TOTAUX} : ligne illisible, impossible ou en double, {','.join(map(str, r.values()))}")
            continue
        galas[date] = {"tous": [len(avec), sum(j["nous"][0] for j in avec), bons, math.fsum(j["nous"][1] for j in avec), perdu],
                       "sûrs": [len(surs), sum(j["nous"][0] for j in surs), bons_surs, 0, 0]}
    return galas, problemes


# ---------------------------------------------------------------- les scores

def perte(p: float) -> float:
    """La log loss : -ln(chance donnée à ce qui est vraiment arrivé). Plus petit = mieux."""
    return -math.log(max(p, 1e-4))


def noter(p_a: float, a_gagne: bool) -> tuple:
    """(bon choix, log loss). Une méthode qui dit 50 % exactement ne choisit personne : un demi bon choix."""
    return 0.5 if p_a == 0.5 else float((p_a > 0.5) == a_gagne), perte(p_a if a_gagne else 1 - p_a)


def marge(bons: float, n: int, z: float = 1.959964) -> tuple:
    """Marge à 95 % d'un pourcentage (intervalle de Wilson)."""
    centre, moitie = (bons + z * z / 2) / (n + z * z), z / (n + z * z) * math.sqrt(bons * (n - bons) / n + z * z / 4)
    return max(0.0, centre - moitie), min(1.0, centre + moitie)


def verdict(bons: float, n: int) -> str:
    """La règle 4, sans rien arrondir : la première ligne vraie."""
    if n < COMBATS_MIN:
        return "pas assez de combats"
    return "prouvé" if marge(bons, n)[0] >= OBJECTIF else "atteint" if bons / n >= OBJECTIF else "pas atteint"


def marge_ecart(galas: list, tirages: int = 4000) -> tuple:
    """Marge à 95 % d'un écart moyen, en retirant au hasard des soirées entières. [(combats, somme des écarts)] par soirée."""
    hasard, moyennes = random.Random(20270116), []
    for _ in range(tirages):
        tires = [galas[int(hasard.random() * len(galas))] for _ in galas]
        moyennes.append(math.fsum(s for _, s in tires) / sum(n for n, _ in tires))
    moyennes.sort()
    return moyennes[tirages // 40], moyennes[tirages - 1 - tirages // 40]


def battue(galas: list) -> tuple:
    """La règle 5 : (« battu ? », la marge de l'écart de log loss). Un écart négatif est bon pour nous."""
    if len(galas) < GALAS_MIN:
        return "trop tôt", f"{len(galas)} gala{'s' * (len(galas) > 1)} sur {GALAS_MIN}"
    bas, haut = marge_ecart(galas)
    return "oui" if haut < 0 else "non" if bas > 0 else "pas clair", f"{virgule(bas, 3, '+')} à {virgule(haut, 3, '+')}"


def juger(predictions: dict, resultats: dict) -> list:
    """Une ligne par combat qui compte : prédit à temps, et gagné par quelqu'un. Pour chaque méthode : (bon choix, log loss)."""
    juges = []
    for i, p in sorted(predictions.items()):
        r, s = resultats.get(i), p["simple"]
        if not r or r["gagnant"] in PAS_COMPTES:
            continue
        nous, eux, fins = noter(float(p["p_m2"]), r["gagnant"] == p["A"]), {"Pile ou face": noter(0.5, True)}, {}
        if s:
            eux |= {nom: noter(float(s[k]), r["gagnant"] == s["A"]) for nom, k in (("Elo", "p_elo"), ("Module 1 (l'ancien)", "p_m1"))}
        for (quoi, issues), vrai in zip(FINS, (r["maniere"], r["round"])):
            for qui, source in (("nous", p), ("eux", s)):
                if source:
                    chances = {k: float(source[f"{quoi}|{k}"]) for k in issues}
                    fins[quoi, qui] = (float(max(issues, key=chances.get) == vrai), perte(chances[vrai]))
        juges.append({"date": p["date"], "noms": {p["A"], p["B"]}, "confiance": float(p["confiance"]), "eux": eux, "fins": fins,
                      "nous": (float(p["choix"] == r["gagnant"]), nous[1])})                 # à 50 % aussi, notre choix est écrit
    return juges


def duels(juges: list, cotes: dict, lesquels: str) -> dict:
    """{autre méthode: {gala: [combats, nos bons choix, les leurs, notre log loss, la leur]}} : toujours les mêmes combats des deux côtés."""
    totaux = defaultdict(lambda: defaultdict(lambda: [0, 0.0, 0.0, 0.0, 0.0]))
    for j in juges:
        for nom, eux in j["eux"].items():
            for k, x in enumerate((1, j["nous"][0], eux[0], j["nous"][1], eux[1])):
                totaux[nom][j["date"]][k] += x
    for date, gala in sorted(cotes.items()):
        if gala[lesquels][0]:
            totaux["Favori des cotes"][date] = gala[lesquels]
    return totaux


def virgule(x: float, decimales: int, signe: str = "") -> str:
    return f"{x:{signe}.{decimales}f}".replace(".", ",")


def pc(x: float) -> str:
    return virgule(100 * x, 1) + " %"


def le(moment: datetime) -> str:
    return "pas encore en ligne" if moment == JAMAIS else f"en ligne le {moment:%Y-%m-%d à %H:%M} UTC"


def moyenne(valeurs) -> float:
    valeurs = list(valeurs)
    return math.fsum(valeurs) / len(valeurs)                           # fsum : le même arrondi avec toutes les versions de Python


def reussite(juges: list) -> str:
    bons, n = sum(j["nous"][0] for j in juges), len(juges)
    return (f"**{bons:.0f} sur {n} ({pc(bons / n)})**, marge à 95 % : {' à '.join(pc(x) for x in marge(bons, n))}. "
            f"Le modèle en attendait {pc(moyenne(j['confiance'] for j in juges))}.")


def test_officiel(juges: list, cotes: dict, rates: int) -> list:
    lignes = [f"## Le test officiel : sûr à {virgule(100 * OFFICIEL, 0)} % ou plus", "", f"But : au moins {virgule(100 * OBJECTIF, 0)} % de bons choix. "
              "Le verdict se lit une seule fois, après le dernier gala de 2027. Avant, ces chiffres bougent beaucoup.", ""]
    juges, cotes = [j for j in juges if j["confiance"] >= OFFICIEL and j["date"] < "2028"], {d: r for d, r in cotes.items() if d < "2028"}
    if not juges:
        return [*lignes, "Aucun combat jugé pour l'instant.", ""]
    lignes += [f"Bons choix : {reussite(juges)} Si l'année s'arrêtait là : **{verdict(sum(j['nous'][0] for j in juges), len(juges))}**."
               + f" Combats de 2027 pas prédits à temps, donc absents d'ici : {rates}." * (rates > 0), "",
               "| Sur les mêmes combats | Combats | Module 2 | L'autre |", "|---|---|---|---|"]
    for nom, galas in duels(juges, cotes, "sûrs").items():
        n, nous, eux = (math.fsum(g[k] for g in galas.values()) for k in range(3))
        lignes.append(f"| {nom} | {n:.0f} | {pc(nous / n)} | {pc(eux / n)} |")
    return lignes + [""]


def tous_les_combats(juges: list, cotes: dict) -> list:
    lignes = ["## Tous les combats, sans choisir", "", f"Bons choix : {reussite(juges)}", "",
              "| Contre | Combats | Module 2 | Log loss | L'autre | Log loss | Battu ? | Écart de log loss, marge à 95 % |", "|---|---|---|---|---|---|---|---|"]
    for nom, galas in duels(juges, cotes, "tous").items():
        n, *totaux = (math.fsum(g[k] for g in galas.values()) for k in range(5))
        nous, eux, notre, leur = (x / n for x in totaux)
        verdict_5, ecart = battue([(g[0], g[3] - g[4]) for _, g in sorted(galas.items())])
        lignes.append(f"| {nom} | {n:.0f} | {pc(nous)} | {virgule(notre, 3)} | {pc(eux)} | {virgule(leur, 3)} | {verdict_5} | {ecart} |")
    manque = sorted({j["date"] for j in juges} - cotes.keys())
    return lignes + ["", *([f"Cotes pas encore ajoutées pour : {', '.join(manque)}.", ""] if manque else []),
                     "Log loss : une note d'erreur. Plus elle est petite, plus les chances annoncées étaient justes. Pile ou face donne toujours 0,693. "
                     "Un écart négatif est bon pour le module 2. Battu : « oui » si toute la marge est sous zéro, « non » si elle est toute au-dessus "
                     "(c'est l'autre qui gagne), « pas clair » si elle contient zéro.", ""]


def comment_ca_finit(juges: list) -> list:
    juges = [j for j in juges if len(j["fins"]) == 4]
    if not juges:
        return []
    lignes = ["## Comment ça finit", "", f"Sur {len(juges)} combats, contre les fréquences du passé dans la même catégorie.", "",
              "| | Module 2 | Log loss | Fréquences | Log loss |", "|---|---|---|---|---|"]
    for quoi, nom in (("manière", "Manière (KO, soumission, décision, autre)"), ("round", "Round (ou à la limite)")):
        cases = [f(moyenne(j["fins"][quoi, qui][k] for j in juges)) for qui in ("nous", "eux") for k, f in ((0, pc), (1, lambda x: virgule(x, 3)))]
        lignes.append(f"| {nom} | {' | '.join(cases)} |")
    return lignes + [""]


def rediger(predictions: dict, resultats: dict, juges: list, cotes: dict) -> str:
    tete = ["# Scores", "", "Écrit par `verifier.py` à partir des fichiers de ce dépôt. Les règles sont dans [REGLES.md](REGLES.md).", ""]
    if not juges:
        return "\n".join(tete + ["Aucun combat n'est encore jugé.", ""])
    soirs = defaultdict(Counter)
    for i, r in resultats.items():
        fini = r["gagnant"] not in PAS_COMPTES
        if fini or i in predictions:
            soirs[r["date"]]["non prédits" if i not in predictions else "jugés" if fini else "pas comptés"] += 1
    for j in juges:
        bon, sur = int(j["nous"][0]), int(j["confiance"] >= OFFICIEL)
        soirs[j["date"]].update({"bons": bon, "sûrs": sur, "bons sûrs": bon * sur})
    rates = sum(c["non prédits"] for d, c in soirs.items() if d < "2028")
    lignes = [*tete, *test_officiel(juges, cotes, rates), *tous_les_combats(juges, cotes), *comment_ca_finit(juges), "## Gala par gala", "",
              f"| Date | Bons choix | Sûr à {virgule(100 * OFFICIEL, 0)} % ou plus | Annulés, reportés, nuls ou sans décision | Pas prédits à temps |", "|---|---|---|---|---|"]
    lignes += [f"| {d} | {c['bons']} sur {c['jugés']} | {c['bons sûrs']} sur {c['sûrs']} | {c['pas comptés']} | {c['non prédits']} |" for d, c in sorted(soirs.items())]
    return "\n".join(lignes + [""])


# ---------------------------------------------------------------- le contrôle complet

def controler(racine, activites=None, aujourdhui=None, brouillon=False) -> tuple:
    """(problèmes, à savoir, texte de SCORES.md). `activites` : ce que GitHub a noté ; sans ça, on lit la date des commits.
    `brouillon` : lire resultats/ dans le dossier, avant le commit, et faire comme si tout était mis en ligne maintenant."""
    aujourdhui, liste, ici = aujourdhui or datetime.now(timezone.utc), commits(racine), arbre(racine, "HEAD")
    heures = {c: t for c, _, t in liste} if activites is None else heures_github(racine, activites)
    premiers, problemes, a_savoir = relire(racine, liste, lambda c: heures.get(c, aujourdhui if brouillon else JAMAIS), aujourdhui)
    problemes += [f"GitHub a noté « {a['activity_type']} » le {a['timestamp']} : l'histoire a été réécrite" for k, a in enumerate(activites or [])
                  if a["activity_type"] in ("force_push", "branch_deletion") or (k and a["activity_type"] == "branch_creation")]
    fichiers, erreurs = lire_chances(racine, premiers)
    problemes += erreurs + verifier_empreintes(racine, premiers) + verifier_versions_a_lire(racine, premiers, fichiers)
    predictions, phrases = officielles(premiers, fichiers)
    if not predictions:
        problemes.append("aucune prédiction n'était en ligne à temps")
    a_savoir += phrases
    a_savoir += [f"{x} : pas un fichier du journal, ignoré" for x in sorted(premiers) if x.startswith(("predictions/", "comparaisons/")) and not SCELLES.fullmatch(x)]
    a_savoir += [f"{x} : nom inconnu dans ce dépôt" for x in sorted({x.split("/")[0] for x in ici} - RANGEMENT)]
    if brouillon:
        ecrits = {f"resultats/{f.name}": f.read_bytes() for f in (Path(racine) / "resultats").glob("*") if f.is_file()}
    else:
        ecrits = {x: contenu(racine, blob) for x, blob in ici.items() if x.startswith("resultats/") and blob != "lien"}
        dossier = git(racine, "-c", "core.quotepath=off", "status", "--porcelain").decode().splitlines()
        a_savoir += [f"{x[3:]} : changé dans ce dossier mais pas dans Git, donc pas lu" for x in dossier]
    a_savoir += [f"{x} : pas un fichier de résultats, ignoré" for x in sorted(ecrits) if not RESULTATS.fullmatch(x) and x != TOTAUX]
    resultats, manques = lire_resultats(ecrits, predictions, aujourdhui)
    a_savoir += [f"{r['A']} contre {r['B']}, {r['date']} : écrit « {r['gagnant']} », donc pas compté"
                 for i, r in sorted(resultats.items()) if i in predictions and r["gagnant"] in PAS_COMPTES]
    juges = juger(predictions, resultats)
    cotes, impossibles = lire_cotes(ecrits.get(TOTAUX, b""), juges)
    return problemes + manques + impossibles, a_savoir, rediger(predictions, resultats, juges, cotes)


def afficher(debut: str, phrases: list) -> None:
    for x in phrases:                                                  # un code de terminal caché dans un nom pourrait effacer une ligne
        print(debut, "".join(c if c.isprintable() else "?" for c in x))


def main() -> None:
    sys.stdout.reconfigure(errors="replace")                           # vieux terminal Windows
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--github", metavar="PROPRIETAIRE/DEPOT")
    p.add_argument("--ecrire", action="store_true")
    args = p.parse_args()
    if git(RACINE, "rev-parse", "--show-prefix").strip():
        sys.exit("verifier.py n'est pas à la racine du dépôt. Rien n'est vérifié.")
    tete = "" if args.ecrire else git(RACINE, "rev-parse", "HEAD").decode().strip()         # --ecrire se lance avant le push
    problemes, a_savoir, texte = controler(RACINE, attendre(args.github, tete) if args.github else None, brouillon=args.ecrire)
    if args.ecrire:
        (RACINE / "SCORES.md").write_bytes(texte.encode("utf-8"))
    elif arbre(RACINE, "HEAD").get("SCORES.md") != git(RACINE, "hash-object", "--stdin", entree=texte.encode("utf-8")).decode().strip():
        (problemes if args.github else a_savoir).append("SCORES.md ne correspond pas aux résultats. Lance : python verifier.py "
                                                        f"--github {args.github or 'PROPRIETAIRE/DEPOT'} --ecrire, puis refais un commit")
    print("Heure utilisée :", "celle de GitHub" if args.github else "la date écrite dans les commits. « En ligne » veut donc seulement dire "
          "« dans un commit » : ajoute --github pour l'heure de GitHub")
    afficher("À SAVOIR  ", a_savoir)
    afficher("PROBLÈME  ", problemes)
    if problemes:
        sys.exit(1)
    print(f"AUCUN PROBLÈME : aucune prédiction changée ni effacée, empreintes conformes{', scores à jour' * bool(args.github)}. "
          "Lis quand même les lignes À SAVOIR.")


if __name__ == "__main__":
    main()

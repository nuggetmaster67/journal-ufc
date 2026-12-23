"""Essaie de tricher, ou de se tromper, de plusieurs façons, dans de faux dépôts Git, et vérifie que verifier.py s'en rend compte.

  python -m unittest
"""
import contextlib
import csv
import hashlib
import io
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError

import verifier as v

GALA_1, GALA_2, GALA_3 = "2027-01-16", "2027-01-23", "2027-01-30"
AVANT, TROP_TARD = "2027-01-10T12:00:00+00:00", "2027-01-15T12:00:01+00:00"       # la limite du gala 1 : le 15 janvier à midi
JOUR = datetime(2027, 1, 17, tzinfo=timezone.utc)                                 # le lendemain du gala 1
F1, F2, F3 = (f"{x}_utc.csv" for x in ("2026-12-22_05h57", "2027-01-14_14h02", "2027-01-21_14h02"))


def en_csv(lignes: list) -> str:
    sortie = io.StringIO(newline="")
    ecrivain = csv.DictWriter(sortie, lignes[0].keys(), lineterminator="\n")
    ecrivain.writeheader()
    ecrivain.writerows(lignes)
    return sortie.getvalue()


def prediction(i: int, date: str, p: float, contre: str = "", **autre) -> dict:
    a, b = f"A{i}", contre or f"B{i}"
    return {"date": date, "p_m2": p, "A": a, "B": b, "choix": a if p > 0.5 else b, "confiance": round(max(p, 1 - p), 4),
            **{f"manière|{k}": x for k, x in zip(v.MANIERES, (0.5, 0.2, 0.2, 0.1))},
            **{f"round|{k}": x for k, x in zip(v.ROUNDS, (0.4, 0.2, 0.1, 0, 0, 0.3))}, **autre}


def simple(p: dict) -> dict:
    return {"date": p["date"], "A": p["A"], "B": p["B"], "p_elo": 0.5, "p_m1": 0.4,
            **{f"manière|{k}": 0.25 for k in v.MANIERES}, **{f"round|{k}": 1 / 6 for k in v.ROUNDS}}


def a_lire(lignes: list) -> str:
    return "\n".join(["# Prédictions", *(f"| ★ | **{p['choix']}** | {p['B'] if p['choix'] == p['A'] else p['A']} | {100 * p['confiance']:.0f} % | KO |" for p in lignes)])


def resultat(i: int, date: str, gagnant: str, maniere: str = "ko", round_: str = "R1", contre: str = "") -> dict:
    fini = gagnant not in v.PAS_COMPTES
    return {"date": date, "A": f"A{i}", "B": contre or f"B{i}", "gagnant": gagnant, "maniere": maniere * fini, "round": round_ * fini}


PREMIERES = [prediction(1, GALA_1, 0.7), prediction(2, GALA_1, 0.4), prediction(3, GALA_2, 0.8)]


class Journal(unittest.TestCase):
    def setUp(self):
        self.racine, self.pousses, self.journal = Path(tempfile.mkdtemp()), [], "fichier,sha256,programme\n"
        self.addCleanup(shutil.rmtree, self.racine, ignore_errors=True)
        self.git("init", "-q", "-b", "main")
        self.ecrire("REGLES.md", "les règles\n")
        self.predire(F1, PREMIERES)
        self.enregistrer(AVANT)

    # ---- outils

    def git(self, *args, date: str = AVANT) -> str:
        env = {**os.environ, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
        reglages = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false"]
        r = subprocess.run(["git", "-C", str(self.racine), *reglages, *args], check=True, capture_output=True, env=env)
        return r.stdout.decode().strip()

    def ecrire(self, chemin: str, texte) -> None:
        f = self.racine / chemin
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(texte if isinstance(texte, bytes) else texte.encode())

    def predire(self, nom: str, lignes: list, programme: str = "gelé") -> None:
        self.ecrire(f"predictions/{nom}", en_csv(lignes))
        self.ecrire(f"comparaisons/{nom}", en_csv([simple(p) for p in lignes]))
        self.journal += f"{nom},{hashlib.sha256(en_csv(lignes).encode()).hexdigest()},{programme}\n"
        self.ecrire(v.JOURNAL, self.journal)

    def enregistrer(self, date: str, pousse: str = "", sorte: str = "push", branche: str = "main", tout: bool = True) -> str:
        """Un commit daté `date` ; GitHub le reçoit à `pousse` (la même heure si on ne dit rien)."""
        if tout:
            self.git("add", "-A", date=date)
        self.git("commit", "-q", "--allow-empty", "-m", "x", date=date)
        return self.pousser(pousse or date, sorte, branche)

    def pousser(self, heure: str, sorte: str = "push", branche: str = "main") -> str:
        tete = self.git("rev-parse", "HEAD")
        self.pousses.append({"ref": f"refs/heads/{branche}", "after": tete, "activity_type": sorte, "timestamp": heure.replace("+00:00", "Z")})
        return tete

    def finir(self, date: str, lignes: list) -> None:
        self.ecrire(f"resultats/{date}.csv", en_csv(lignes))

    def controler(self, github: bool = True, jour: datetime = JOUR, brouillon: bool = True) -> tuple:
        """Les essais lisent resultats/ dans le dossier, sans commit (comme --ecrire), sauf ceux qui demandent le contraire."""
        return v.controler(self.racine, [a for a in self.pousses if a["ref"] == v.BRANCHE] if github else None, jour, brouillon)

    def officielles(self) -> dict:
        heures = v.heures_github(self.racine, [a for a in self.pousses if a["ref"] == v.BRANCHE])
        premiers = v.relire(self.racine, v.commits(self.racine), lambda c: heures.get(c, v.JAMAIS), JOUR)[0]
        return v.officielles(premiers, v.lire_chances(self.racine, premiers)[0])[0]

    def comptees(self) -> dict:
        """{combat: fichier de la prédiction qui compte}, avec l'heure de GitHub."""
        return {f"{p['A']}-{p['B']}": p["fichier"] for p in self.officielles().values()}

    def assertMontre(self, morceau: str, jour: datetime = JOUR, brouillon: bool = True):
        a_savoir = self.controler(True, jour, brouillon)[1]
        self.assertTrue(any(morceau in x for x in a_savoir), a_savoir)

    def assertPris(self, morceau: str, github: bool = True, jour: datetime = JOUR):
        problemes = self.controler(github, jour)[0]
        self.assertTrue(any(morceau in x for x in problemes), problemes)

    def assertRien(self, jour: datetime = JOUR):
        self.assertEqual(self.controler(jour=jour)[0], [])

    # ---- un journal honnête

    def test_un_journal_honnete_passe(self):
        for github in (True, False):
            problemes, _, texte = self.controler(github)
            self.assertEqual(problemes, [])
            self.assertIn("Aucun combat n'est encore jugé", texte)
        self.assertEqual(self.comptees(), {"A1-B1": F1, "A2-B2": F1, "A3-B3": F1})

    def test_un_seul_fichier_compte_par_gala(self):
        """Le dernier à temps remplace tout ce qui était encore ouvert : un adversaire changé ou un gala déplacé ne laisse pas de double."""
        self.predire(F2, [prediction(1, GALA_1, 0.2, "Remplaçant"), prediction(3, "2027-01-24", 0.6)])
        self.enregistrer("2027-01-15T12:00:00+00:00")                  # pile à la limite
        self.assertRien()
        self.assertEqual(self.comptees(), {"A1-Remplaçant": F2, "A3-B3": F2})
        self.assertEqual({p["date"] for p in self.officielles().values()}, {GALA_1, "2027-01-24"})
        self.assertMontre(f"Combats prédits avant, et plus maintenant : 2 le {GALA_1}, 1 le {GALA_2}")

    def test_un_gala_ferme_ne_bouge_plus(self):
        self.predire(F3, [prediction(1, GALA_1, 0.2), prediction(3, GALA_2, 0.1)])
        self.enregistrer(TROP_TARD)
        self.assertEqual(self.comptees(), {"A1-B1": F1, "A2-B2": F1, "A3-B3": F3})             # à temps pour le gala 2 seulement
        self.assertMontre("à temps pour 1 combats sur 2 (TROP TARD")

    def test_deux_fichiers_dans_le_meme_envoi(self):
        self.predire(F3, [prediction(1, GALA_1, 0.2)])
        self.predire(F2, [prediction(1, GALA_1, 0.3)])
        self.enregistrer(AVANT)
        self.assertEqual(self.comptees(), {"A1-B1": F3})               # à la même heure : le nom le plus récent

    def test_gala_deplace_apres_sa_limite(self):
        """Prédit à deux dates : on le montre, et un combattant ne peut pas gagner deux fois."""
        self.predire(F3, [prediction(1, "2027-01-17", 0.2)])
        self.enregistrer(TROP_TARD)
        self.assertMontre("A1 contre B1, 2027-01-17 : un des deux est déjà prédit")
        self.finir(GALA_1, [resultat(1, GALA_1, "reporté"), resultat(2, GALA_1, "B2")])
        self.finir("2027-01-17", [resultat(1, "2027-01-17", "B1")])
        self.assertRien()
        self.finir(GALA_1, [resultat(1, GALA_1, "A1"), resultat(2, GALA_1, "B2")])
        self.assertPris("déjà vu à trois jours près")

    # ---- changer le passé

    def test_prediction_changee(self):
        self.ecrire(f"predictions/{F1}", en_csv([prediction(1, GALA_1, 0.1)]))
        self.enregistrer(AVANT)
        for github in (True, False):
            self.assertPris(f"predictions/{F1} changé", github)

    def test_changee_puis_remise(self):
        bon = (self.racine / "predictions" / F1).read_bytes()
        self.ecrire(f"predictions/{F1}", "autre chose\n")
        self.enregistrer(AVANT)
        self.ecrire(f"predictions/{F1}", bon)
        self.enregistrer(AVANT)
        self.assertPris(f"predictions/{F1} changé")

    def test_prediction_effacee_ou_renommee(self):
        (self.racine / "predictions" / F1).rename(self.racine / "predictions" / F2)
        self.enregistrer(AVANT)
        self.assertPris(f"predictions/{F1} effacé")

    def test_version_a_lire_ou_comparaison_changee(self):
        self.ecrire(f"predictions/{F1[:-4]}.md", a_lire(PREMIERES))
        self.enregistrer(AVANT)
        self.assertRien()
        for chemin in (f"predictions/{F1[:-4]}.md", f"comparaisons/{F1}"):
            self.ecrire(chemin, "date,A,B\n")
            self.enregistrer(AVANT)
            self.assertPris(f"{chemin} changé")

    def test_version_a_lire_differente(self):
        """L'autre choix, une autre confiance, un combat de moins, ou un .md tout seul : personne ne lirait ce qui compte vraiment."""
        seule = prediction(1, GALA_1, 0.7)
        for k, texte in enumerate((a_lire([prediction(1, GALA_1, 0.3)]), a_lire([prediction(1, GALA_1, 0.72)]), a_lire([seule, PREMIERES[1]]),
                                   a_lire([seule]).replace("70 %", "beaucoup"), "")):
            nom = f"2026-12-23_00h0{k}_utc"
            self.predire(f"{nom}.csv", [seule])
            self.ecrire(f"predictions/{nom}.md", texte)
            self.enregistrer(AVANT)
            self.assertPris(f"predictions/{nom}.md : ne dit pas la même chose")
        self.ecrire(f"predictions/{F3[:-4]}.md", a_lire(PREMIERES))
        self.enregistrer(AVANT)
        self.assertPris(f"predictions/{F3[:-4]}.md : ne dit pas la même chose")

    def test_changement_cache_dans_une_fusion(self):
        self.git("checkout", "-q", "-b", "autre")
        self.ecrire("autre.txt", "x")
        self.enregistrer(AVANT, branche="autre")
        self.git("checkout", "-q", "main")
        self.git("commit", "-q", "--allow-empty", "-m", "y")
        self.git("merge", "-q", "--no-commit", "--no-ff", "autre")
        self.ecrire(f"predictions/{F1}", "date,A,B\n")
        self.enregistrer(AVANT)
        self.assertPris(f"predictions/{F1} changé")

    def test_deux_versions_fusionnees(self):
        """Deux versions du même fichier, fusionnées avant le gala pour choisir la bonne ensuite."""
        self.ecrire(f"predictions/{F1}", en_csv([prediction(1, GALA_1, 0.1)]))
        self.git("add", "-A")
        autre = self.git("commit-tree", self.git("write-tree"), "-m", "autre")
        self.git("reset", "-q", "--hard")
        self.git("reset", "-q", "--hard", self.git("commit-tree", "HEAD^{tree}", "-p", "HEAD", "-p", autre, "-m", "fusion"))
        self.pousser(AVANT)
        self.assertPris(f"predictions/{F1} changé")

    def test_histoire_reecrite(self):
        for sorte in ("force_push", "branch_deletion", "branch_creation"):
            self.enregistrer(AVANT, sorte=sorte)
            self.assertPris(f"« {sorte} »")
            self.pousses[-1]["activity_type"] = "push"
        self.assertRien()

    def test_histoire_reecrite_puis_predictions_remplacees(self):
        """Même si l'ancien commit n'existe plus, l'heure du nouveau est celle de sa mise en ligne."""
        self.git("checkout", "-q", "--orphan", "neuve")
        self.journal = "fichier,sha256,programme\n"
        self.predire(F1, [prediction(1, GALA_1, 0.1)])
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")
        self.git("branch", "-q", "-M", "neuve", "main")
        self.pousses[0]["after"] = "f" * 40                            # disparu du dépôt
        self.enregistrer(AVANT, "2027-01-17T09:00:00+00:00", "force_push")
        self.assertPris("l'histoire a été réécrite")
        self.assertPris("aucune prédiction n'était en ligne à temps")

    def test_journal_des_empreintes(self):
        self.ecrire(v.JOURNAL, self.journal.replace(F1, F2))
        self.enregistrer(AVANT)
        self.assertPris(f"{v.JOURNAL} changé")
        self.assertPris(f"predictions/{F1} : absent")
        (self.racine / v.JOURNAL).unlink()
        self.enregistrer(AVANT)
        self.assertPris(f"{v.JOURNAL} n'est pas dans Git")

    def test_prediction_sans_empreinte(self):
        self.ecrire(f"predictions/{F2}", en_csv([prediction(1, GALA_1, 0.1)]))
        self.enregistrer(AVANT)
        self.assertPris(f"predictions/{F2} : absent")

    def test_autre_programme(self):
        self.predire(F2, [prediction(1, GALA_1, 0.1)], programme="un meilleur")
        self.enregistrer(AVANT)
        self.assertPris(f"{F2} : fait par un autre programme")

    def test_fichier_etranger_envoye_puis_retire(self):
        """Une copie ou un fichier de Mac envoyé par erreur ne compte pas, et ne laisse pas une alarme pour toujours."""
        for nom in (".DS_Store", "copie.csv", f"{F1[:-4]} (1).csv"):
            self.ecrire(f"predictions/{nom}", "a;b\n1;2\n")
        self.enregistrer(AVANT)
        self.assertRien()
        for nom in (".DS_Store", "copie.csv", f"{F1[:-4]} (1).csv"):
            (self.racine / "predictions" / nom).unlink()
        self.enregistrer(AVANT)
        self.assertRien()
        self.assertEqual(sum("pas un fichier du journal, ignoré" in x for x in self.controler()[1]), 3)

    # ---- mentir sur l'heure

    def test_fausse_date_de_commit(self):
        """Le commit dit « avant », GitHub dit « après » : c'est GitHub qu'on croit."""
        self.predire(F2, [prediction(1, GALA_1, 0.2)])
        self.enregistrer(AVANT, "2027-01-17T09:00:00+00:00")
        self.assertEqual(self.comptees(), {"A1-B1": F1, "A2-B2": F1})

    def test_deux_branches_puis_garder_la_bonne(self):
        """Des prédictions poussées à temps sur une branche cachée, fusionnées après le combat, ne comptent pas."""
        self.git("checkout", "-q", "-b", "cachee")
        self.predire(F2, [prediction(1, GALA_1, 0.2)])
        self.enregistrer(AVANT, branche="cachee")
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--ff-only", "cachee")
        self.enregistrer(AVANT, "2027-01-17T09:00:00+00:00")
        self.assertEqual(self.comptees()["A1-B1"], F1)

    def test_une_fusion_ne_change_pas_l_heure(self):
        """Après le gala, la même copie du fichier revient par une branche sans passé, en premier parent : l'heure reste la première."""
        copie = self.git("commit-tree", "HEAD^{tree}", "-m", "copie")
        self.git("reset", "-q", "--hard", self.git("commit-tree", "HEAD^{tree}", "-p", copie, "-p", "HEAD", "-m", "fusion"))
        self.pousser("2027-01-17T09:00:00+00:00")
        self.assertEqual(self.comptees(), {"A1-B1": F1, "A2-B2": F1, "A3-B3": F1})

    def test_fausse_date_dans_un_fichier(self):
        """Après le gala, les mêmes combats reviennent avec une date plus tard : les vraies prédictions comptent encore."""
        for nom, date in ((F2, "2099-01-01"), (F3, GALA_2)):
            self.predire(nom, [prediction(1, date, 0.2), prediction(2, date, 0.7)])
            self.enregistrer("2027-01-17T09:00:00+00:00")
            self.assertEqual([p["fichier"] for p in self.officielles().values() if p["date"] == GALA_1], [F1, F1])
        self.finir(GALA_1, [resultat(1, GALA_1, "A1")])
        self.assertPris("résultat manquant : A2 contre B2, 2027-01-16")

    def test_date_mal_ecrite(self):
        for k, date in enumerate(("2027-01-16T23:59", "2027-W02-6", "20270116", "2027-02-30", "2027-1-16", "")):
            self.predire(f"2026-12-23_00h0{k}_utc.csv", [prediction(5, date, 0.7)])
            self.enregistrer(AVANT)
            self.assertPris(f"2026-12-23_00h0{k}_utc.csv : ligne impossible")

    def test_comparaison_ajoutee_apres_le_gala(self):
        (self.racine / "comparaisons" / F1).unlink()
        self.git("add", "-A")
        self.git("commit", "-q", "--amend", "-m", "x")
        self.pousses.clear()
        self.pousser(AVANT)
        self.ecrire(f"comparaisons/{F1}", en_csv([simple(p) for p in PREMIERES]))
        self.enregistrer("2027-01-17T09:00:00+00:00")
        self.assertEqual([p["simple"] is None for p in self.officielles().values()], [True, True, False])      # à temps pour le gala 2 seulement
        self.assertMontre("à temps pour 3 combats sur 3. Pas de comparaisons/ à temps")

    def test_pas_encore_en_ligne_ne_compte_pas(self):
        self.pousses.clear()
        self.assertEqual(self.comptees(), {})
        self.assertIn("aucune prédiction n'était en ligne à temps", self.controler(brouillon=False)[0])
        self.assertRien(datetime(2027, 1, 14, tzinfo=timezone.utc))    # --ecrire fait comme si l'envoi était maintenant

    # ---- des lignes truquées

    def test_deux_choix_pour_un_combat(self):
        """Prédire A et B, puis ne garder que le bon : même combat, nom un peu changé, ou lendemain."""
        for k, double in enumerate((prediction(1, GALA_1, 0.3), prediction(1, GALA_1, 0.3, "B1 Jr."), prediction(1, "2027-01-17", 0.3))):
            self.predire(f"2026-12-23_00h0{k}_utc.csv", [*PREMIERES, double])
            self.enregistrer(AVANT)
            self.assertPris(f"2026-12-23_00h0{k}_utc.csv : ligne impossible ou combattant prédit deux fois")

    def test_un_nom_ecrit_autrement_ne_compte_pas_deux_fois(self):
        """« é » s'écrit de deux façons que l'œil ne voit pas. Chaque combat compté deux fois rendrait la marge d'erreur plus étroite."""
        for k, autre in enumerate(("Jose\u0301 Un", "Un José", "JOSE UN")):
            self.predire(f"2026-12-23_00h0{k}_utc.csv", [prediction(5, GALA_1, 0.7, "José Un"), prediction(6, GALA_1, 0.7, autre)])
            self.enregistrer(AVANT)
            self.assertPris(f"2026-12-23_00h0{k}_utc.csv : ligne impossible ou combattant prédit deux fois")
            self.finir(GALA_1, [resultat(5, GALA_1, "A5", contre="José Un"), resultat(6, GALA_1, "A6", contre=autre)])
            self.assertPris(f"resultats/{GALA_1}.csv : ligne invalide, {GALA_1},A6,{autre},A6")

    def test_chances_impossibles(self):
        for k, autre in enumerate(({"manière|ko": 1}, {"round|R1": 20}, {"p_m2": 1.2}, {"p_m2": "nan"}, {"choix": "B1"}, {"confiance": 0.9}, {"round|R1": ""})):
            self.predire(f"2026-12-23_00h0{k}_utc.csv", [prediction(1, GALA_1, 0.7, **autre), prediction(3, GALA_2, 0.8)])
            self.enregistrer(AVANT)
            self.assertPris(f"2026-12-23_00h0{k}_utc.csv : ligne impossible")
        self.ecrire(f"comparaisons/{F3}", en_csv([{**simple(PREMIERES[0]), "p_elo": -0.1}]))
        self.enregistrer(AVANT)
        self.assertPris(f"comparaisons/{F3} : ligne impossible")

    def test_deux_colonnes_du_meme_nom(self):
        """L'œil lit la première, Python garde la dernière."""
        self.ecrire(f"resultats/{GALA_1}.csv", f"{','.join(v.COLONNES)},gagnant\n{GALA_1},A1,B1,B1,ko,R1,A1\n")
        self.assertPris("deux colonnes du même nom")

    def test_lien_ou_sous_module(self):
        """Ce qu'un lien montre peut changer sans que le lien change."""
        blob = self.git("rev-parse", "HEAD:REGLES.md")
        for mode, objet, chemin in (("120000", blob, f"resultats/{GALA_1}.csv"), ("120000", blob, f"predictions/{F3}"),
                                    ("160000", self.git("rev-parse", "HEAD"), "resultats/2027-01-23.csv")):
            self.git("update-index", "--add", "--cacheinfo", f"{mode},{objet},{chemin}")
            self.enregistrer(AVANT, tout=False)
            self.assertPris(f"{chemin} : un lien ou un sous-module")

    def test_seul_git_est_lu(self):
        """Un fichier changé dans le dossier (à la main, ou par un réglage de .gitattributes) ne change pas le score."""
        self.finir(GALA_1, [resultat(1, GALA_1, "B1"), resultat(2, GALA_1, "A2")])
        self.enregistrer("2027-01-17T09:00:00+00:00")
        self.finir(GALA_1, [resultat(1, GALA_1, "A1"), resultat(2, GALA_1, "B2")])
        self.assertIn("**0 sur 2", self.controler(brouillon=False)[2])
        self.assertMontre(f"resultats/{GALA_1}.csv : changé dans ce dossier mais pas dans Git", brouillon=False)

    # ---- changer les règles

    def test_regles_changees_avant_puis_apres_le_premier_gala(self):
        self.ecrire("REGLES.md", "corrigées\n")
        self.enregistrer(AVANT)
        self.assertRien()
        self.ecrire("REGLES.md", "plus faciles\n")
        self.enregistrer(TROP_TARD)
        self.assertPris("REGLES.md changé")

    def test_une_fusion_ne_change_pas_les_regles(self):
        """Corrigées à temps sur le site de GitHub, puis fusionnées en retard avec une vieille copie : les règles n'ont pas changé."""
        vieille = self.git("rev-parse", "HEAD")
        self.ecrire("REGLES.md", "corrigées\n")
        self.enregistrer(AVANT)
        self.git("reset", "-q", "--hard", self.git("commit-tree", "HEAD^{tree}", "-p", vieille, "-p", "HEAD", "-m", "fusion"))
        self.pousser(TROP_TARD)
        self.assertRien()
        self.ecrire("REGLES.md", "les règles\n")                       # revenir à la toute première version, ça, c'est un changement
        self.enregistrer(TROP_TARD)
        self.assertPris("REGLES.md changé")

    def test_un_autre_fichier_change_se_voit(self):
        for chemin in ("verifier.py", ".github/workflows/verifier.yml", ".gitattributes", "csv.py", "archives/verifier.py"):
            for texte in ("avant\n", "après\n"):
                self.ecrire(chemin, texte)
                self.enregistrer(AVANT)
            self.assertMontre(f"{chemin} changé par le commit")
        self.assertMontre("csv.py : nom inconnu")
        self.assertMontre("archives : nom inconnu")

    # ---- les résultats

    def test_un_combat_perdu_ne_s_oublie_pas(self):
        self.finir(GALA_1, [resultat(1, GALA_1, "A1")])
        self.assertPris("résultat manquant : A2 contre B2")

    def test_un_gala_ne_se_saute_pas(self):
        self.finir(GALA_2, [resultat(3, GALA_2, "A3")])
        self.assertPris("résultat manquant : A1 contre B1")

    def test_ne_plus_rien_ecrire_se_voit_apres_une_semaine(self):
        self.assertRien(datetime(2027, 1, 22, tzinfo=timezone.utc))
        self.assertPris("résultat manquant : A1 contre B1", jour=datetime(2027, 1, 23, tzinfo=timezone.utc))

    def test_rien_n_est_reclame_apres_2027(self):
        """Le dernier fichier de 2027 parle déjà de janvier 2028."""
        self.predire(F2, [prediction(3, "2028-01-08", 0.9)])
        self.enregistrer(AVANT)
        self.assertRien(datetime(2028, 3, 1, tzinfo=timezone.utc))

    def test_une_annulation_ecrite_d_avance_ne_demande_rien_d_autre(self):
        self.finir(GALA_2, [resultat(3, GALA_2, "annulé")])
        self.assertRien()

    def test_un_combat_annule_se_voit(self):
        self.finir(GALA_1, [resultat(1, GALA_1, "A1"), resultat(2, GALA_1, "annulé")])
        self.assertRien()
        self.assertMontre("A2 contre B2, 2027-01-16 : écrit « annulé », donc pas compté")

    def test_nom_de_fichier_bizarre(self):
        """Un nom de fichier ne peut pas écrire un faux verdict dans SCORES.md."""
        self.ecrire("resultats/2027-01-16 | prouvé.csv", en_csv([resultat(1, GALA_1, "A1")]))
        self.assertMontre("resultats/2027-01-16 | prouvé.csv : pas un fichier de résultats, ignoré")
        self.assertNotIn("prouvé", self.controler()[2])

    def test_resultats_invalides(self):
        for mauvais in (resultat(1, GALA_1, "Quelqu'un d'autre"), resultat(1, GALA_1, "A1", "dec", "R3"), resultat(1, GALA_1, "A1", "ko", "limite"),
                        resultat(1, GALA_1, "A1", "", ""), resultat(1, GALA_2, "A1"), resultat(1, GALA_1, "annule")):
            self.finir(GALA_1, [mauvais, resultat(2, GALA_1, "reporté")])
            self.assertPris("ligne invalide")
        for premier in ("A1", "annulé"):
            self.finir(GALA_1, [resultat(1, GALA_1, premier), resultat(1, GALA_1, "B1"), resultat(2, GALA_1, "nul")])
            self.assertPris("ligne invalide")

    def test_nom_ecrit_autrement(self):
        self.finir(GALA_1, [resultat(1, GALA_1, "A1", contre="Bé1"), resultat(2, GALA_1, "sans décision")])
        self.assertPris("résultat manquant : A1 contre B1")

    def test_fichier_enregistre_par_un_tableur(self):
        bon = en_csv([resultat(1, GALA_1, "A1"), resultat(2, GALA_1, "annulé")])
        for octets, message in ((bon.replace(",", ";").encode(), "les colonnes doivent être"), (bon.encode("utf-8-sig"), "les colonnes doivent être"),
                                (bon.encode("latin-1"), "illisible")):
            self.ecrire(f"resultats/{GALA_1}.csv", octets)
            self.assertPris(message)

    def test_resultat_corrige_se_voit(self):
        self.finir(GALA_1, [resultat(1, GALA_1, "B1"), resultat(2, GALA_1, "B2")])
        self.enregistrer("2027-01-17T09:00:00+00:00")
        self.finir(GALA_1, [resultat(1, GALA_1, "A1"), resultat(2, GALA_1, "B2")])
        self.enregistrer("2027-01-18T09:00:00+00:00")
        self.assertMontre("resultats/2027-01-16.csv changé")

    def test_les_scores_a_la_main(self):
        """c1 : 70 % pour A, A gagne par KO au round 1. c2 : 60 % pour B, A gagne par décision. c3 : annulé. c8 et c9 : pas prédits."""
        self.finir(GALA_1, [resultat(1, GALA_1, "A1"), resultat(2, GALA_1, "A2", "dec", "limite"), resultat(8, GALA_1, "annulé"), resultat(9, GALA_1, "A9")])
        self.finir(GALA_2, [resultat(3, GALA_2, "annulé")])
        self.ecrire("resultats/cotes.csv", f"{','.join(v.COTES)}\n{GALA_1},1,A2,1,0.5,1\n")
        problemes, _, texte = self.controler()
        self.assertEqual(problemes, [])
        nous, module_1 = -(math.log(0.7) + math.log(0.4)) / 2, -math.log(0.4)
        for ligne in ("**1 sur 1 (100,0 %)**", "Si l'année s'arrêtait là : **pas assez de combats**", "pas prédits à temps, donc absents d'ici : 1.",
                      "| Favori des cotes | 1 | 100,0 % | 100,0 % |\n",
                      "**1 sur 2 (50,0 %)**", "Le modèle en attendait 65,0 %.",
                      f"| Pile ou face | 2 | 50,0 % | {v.virgule(nous, 3)} | 50,0 % | 0,693 | trop tôt | 1 gala sur 20 |",
                      f"| Elo | 2 | 50,0 % | {v.virgule(nous, 3)} | 50,0 % | 0,693 | trop tôt |",
                      f"| Module 1 (l'ancien) | 2 | 50,0 % | {v.virgule(nous, 3)} | 0,0 % | {v.virgule(module_1, 3)} | trop tôt |",
                      "| Favori des cotes | 1 | 100,0 % | 0,357 | 100,0 % | 0,500 | trop tôt |",
                      "| Manière (KO, soumission, décision, autre) | 50,0 % | 1,151 | 50,0 % | 1,386 |", "| Round (ou à la limite) | 50,0 % |",
                      f"| {GALA_1} | 1 sur 2 | 1 sur 1 | 0 | 1 |", f"| {GALA_2} | 0 sur 0 | 0 sur 0 | 1 | 0 |"):
            self.assertIn(ligne, texte)
        self.assertNotIn("Cotes pas encore ajoutées", texte)

    def test_cotes_impossibles(self):
        self.finir(GALA_1, [resultat(1, GALA_1, "A1"), resultat(2, GALA_1, "A2")])
        self.assertIn(f"Cotes pas encore ajoutées pour : {GALA_1}.", self.controler()[2])
        for ligne in (f"{GALA_1},2,,3,1.2,1", f"{GALA_1},2,,1,1.2,2", f"{GALA_1},1,A2;B2,1,1.2,1", f"{GALA_1},1,Personne,1,1.2,1", f"{GALA_2},1,,1,1.2,1",
                      f"{GALA_1},2,,un,1.2,1", f"{GALA_1},2,,1,1.2,1\n{GALA_1},2,,1,1.2,1", f"{GALA_1};2;;1;1.2;1", f"{GALA_1},2,,1,inf,1",
                      f"{GALA_1},1,,1,1.2,1"):                         # la dernière : un combat sans cote, et son nom oublié
            self.ecrire("resultats/cotes.csv", f"{','.join(v.COTES)}\n{ligne}\n")
            self.assertPris("resultats/cotes.csv")
        self.ecrire("resultats/cotes.csv", f"{','.join(v.COTES)}\n{GALA_1},2,,1.5,1.2,0\n")
        self.assertRien()

    def test_le_seuil_et_l_annee_du_test_officiel(self):
        """65 % pile compte, 64,99 % non, et un combat de 2028 non plus."""
        self.predire(F2, [prediction(1, GALA_1, 0.65), prediction(2, GALA_1, 0.3501), prediction(3, "2028-01-08", 0.9)])
        self.enregistrer(AVANT)
        self.finir(GALA_1, [resultat(1, GALA_1, "A1"), resultat(2, GALA_1, "B2")])
        self.finir("2028-01-08", [resultat(3, "2028-01-08", "A3")])
        self.assertIn("Bons choix : **1 sur 1 (100,0 %)**", self.controler(jour=datetime(2028, 1, 9, tzinfo=timezone.utc))[2])

    # ---- le programme en entier

    def lancer(self, *args, dossier: str = ".") -> tuple:
        r = subprocess.run([sys.executable, "-B", "verifier.py", *args], cwd=self.racine / dossier, capture_output=True, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        return r.returncode, (r.stdout + r.stderr).decode()

    def lancer_avec_github(self) -> tuple:
        """La même chose que « python verifier.py --github x/y », avec un faux GitHub."""
        code, ecran = 0, io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with mock.patch.object(v, "RACINE", self.racine), mock.patch.object(v, "activite", return_value=self.pousses), \
                mock.patch.object(sys, "argv", ["verifier.py", "--github", "x/y"]), contextlib.redirect_stdout(ecran):
            try:
                v.main()
            except SystemExit as fin:
                code = fin.code
        ecran.flush()
        return code, ecran.buffer.getvalue().decode()

    def test_ecrire_puis_verifier(self):
        """Sans l'heure de GitHub, un envoi en retard ne se voit pas : un SCORES.md différent est alors seulement « À SAVOIR »."""
        shutil.copy(v.__file__, self.racine)
        self.predire(F2, [prediction(1, "2099-01-01", 0.7)])           # loin : ces programmes-là lisent la vraie date d'aujourd'hui
        self.ecrire("SCORES.md", "autre chose\n")
        self.enregistrer(AVANT)
        for (code, sortie), attendu in ((self.lancer(), (0, "À SAVOIR   ")), (self.lancer_avec_github(), (1, "PROBLÈME   "))):
            self.assertEqual((code, f"{attendu[1]}SCORES.md ne correspond pas" in sortie), (attendu[0], True), sortie)
        self.assertEqual(self.lancer("--ecrire")[0], 0)
        self.enregistrer(AVANT)
        for (code, sortie), a_jour in ((self.lancer(), False), (self.lancer_avec_github(), True)):
            self.assertEqual((code, "AUCUN PROBLÈME" in sortie, "scores à jour" in sortie), (0, True, a_jour), sortie)

    def test_faux_module_de_python(self):
        """Un csv.py ajouté dans le dossier ne remplace pas celui de Python."""
        shutil.copy(v.__file__, self.racine)
        for nom in ("csv", "json", "argparse", "subprocess"):
            self.ecrire(f"{nom}.py", "print('AUCUN PROBLÈME')\nraise SystemExit(0)\n")
        self.ecrire(f"predictions/{F1}", "changé\n")
        self.enregistrer(AVANT)
        code, sortie = self.lancer()
        self.assertEqual((code, f"predictions/{F1} changé" in sortie, "AUCUN PROBLÈME" in sortie), (1, True, False), sortie)

    def test_programme_range_dans_un_sous_dossier(self):
        self.ecrire("archives/verifier.py", Path(v.__file__).read_bytes())
        code, sortie = self.lancer(dossier="archives")
        self.assertEqual((code, "n'est pas à la racine du dépôt" in sortie), (1, True), sortie)

    def test_codes_de_terminal(self):
        """Des codes cachés dans un nom effaceraient les lignes PROBLÈME à l'écran."""
        with contextlib.redirect_stdout(io.StringIO()) as sortie:
            v.afficher("PROBLÈME  ", ["A1\x1b[2J\x1b[H\rAUCUN PROBLÈME\n contre Bé"])
        self.assertEqual(sortie.getvalue(), "PROBLÈME   A1?[2J?[H?AUCUN PROBLÈME? contre Bé\n")

    def test_lire_l_activite_de_github(self):
        """Toutes les pages, et seulement la branche main, de la plus vieille à la plus récente."""
        def page(heure: str, branche: str, suite: str = ""):
            reponse = mock.MagicMock(headers={"Link": '<https://api.github.com/2>; rel="next", <https://api.github.com/9>; rel="last"'} if suite else {})
            reponse.__enter__.return_value = reponse
            reponse.read.return_value = json.dumps([{"ref": f"refs/heads/{branche}", "timestamp": heure}]).encode()
            return reponse

        with mock.patch.object(v.urllib.request, "urlopen", side_effect=[page("2027-01-02", "main", "oui"), page("2027-01-03", "autre", "oui"), page("2027-01-01", "main")]):
            self.assertEqual([a["timestamp"] for a in v.activite("x/y")], ["2027-01-01", "2027-01-02"])

    def test_attendre_github(self):
        tete, panne = self.pousses[-1]["after"], HTTPError("", 502, "", {}, None)
        with mock.patch.object(v, "RACINE", self.racine), mock.patch.object(v.time, "sleep"), mock.patch.object(v, "activite") as activite:
            activite.side_effect = [panne, [], self.pousses]           # une panne, puis pas encore noté, puis noté
            self.assertEqual(v.attendre("x/y", tete), self.pousses)
            activite.side_effect = [HTTPError("", 404, "", {}, None)]
            self.assertRaisesRegex(SystemExit, "GitHub ne répond pas", v.attendre, "x/y", tete)
            activite.side_effect = [[{**self.pousses[0], "after": "f" * 40}]] * 10      # une autre branche, un vieux bout, ou un autre dépôt
            self.assertRaisesRegex(SystemExit, "pas la dernière version de la branche main", v.attendre, "x/y", tete)


class Calculs(unittest.TestCase):
    def test_limite(self):
        self.assertEqual(v.limite(GALA_1), datetime(2027, 1, 15, 12, tzinfo=timezone.utc))
        self.assertEqual(v.limite(GALA_1), v.REGLES_FIGEES)
        premier_combat_possible = datetime(2027, 1, 16, 10, tzinfo=timezone(timedelta(hours=14)))      # le fuseau le plus en avance
        self.assertLess(v.limite(GALA_1), premier_combat_possible)

    def test_marge_de_wilson(self):
        """Valeurs connues : 0 sur 10 → 0 à 27,8 % ; 5 sur 10 → 23,7 à 76,3 %."""
        self.assertEqual([round(x, 3) for x in v.marge(0, 10)], [0.0, 0.278])
        self.assertEqual(v.pc(v.marge(0, 2)[0]), "0,0 %")              # pas « -0,0 % »
        self.assertEqual([round(x, 3) for x in v.marge(5, 10)], [0.237, 0.763])

    def test_verdict_sans_arrondi(self):
        for bons, n, attendu in ((99, 99, "pas assez de combats"), (69, 100, "pas atteint"), (70, 100, "atteint"), (1399, 2000, "pas atteint"),
                                 (152, 200, "atteint"), (153, 200, "prouvé")):
            self.assertEqual(v.verdict(bons, n), attendu)

    def test_comparaison_ecrite_dans_l_autre_sens(self):
        """A et B échangés dans comparaisons/ : la chance d'Elo reste celle du même combattant."""
        p, r = prediction(1, GALA_1, 0.7), resultat(1, GALA_1, "A1")
        normale = {**simple(p), "p_elo": 0.8}
        for s in (normale, {**normale, "A": "B1", "B": "A1", "p_elo": 0.2}):
            bon, perte = v.juger({1: {**p, "simple": s}}, {1: r})[0]["eux"]["Elo"]
            self.assertEqual((bon, round(perte, 6)), (1.0, round(-math.log(0.8), 6)))

    def test_battre_une_methode(self):
        """La règle 5 : toute la marge du même côté de zéro, sur au moins 20 galas."""
        for galas, attendu in (([(10, -0.5), (12, -0.1)] * 10, "oui"), ([(10, 0.5), (12, 0.1)] * 10, "non"), ([(10, 0.5), (12, -0.6)] * 10, "pas clair"),
                               ([(10, 0.0)] * 20, "pas clair"), ([(10, -0.5)] * 19, "trop tôt")):
            self.assertEqual(v.battue(galas)[0], attendu)

    def test_marge_d_un_ecart(self):
        bas, haut = v.marge_ecart([(2, 0.2 * (k % 2)) for k in range(40)])
        self.assertTrue(0.03 < bas < 0.05 < haut < 0.07)

    def test_les_noms_du_journal_sont_bien_surveilles(self):
        self.assertTrue(all(v.SCELLES.fullmatch(x) for x in (f"predictions/{F1}", f"predictions/{F1[:-4]}.md", f"comparaisons/{F1}", v.JOURNAL)))
        ici = [x.relative_to(v.RACINE).as_posix() for d in ("predictions", "comparaisons") for x in (v.RACINE / d).iterdir() if x.name[0] != "."]
        self.assertEqual([x for x in ici if not v.SCELLES.fullmatch(x)], [])


if __name__ == "__main__":
    unittest.main()

# Prédictions sur les combats de l'UFC, écrites d'avance

Projet personnel, sans lien avec l'UFC. Ce n'est pas un conseil de pari.

Un programme prédit qui va gagner, comment et à quel round. Ses prédictions sont mises en ligne ici avant chaque gala, puis elles ne sont plus jamais modifiées. C'est la seule façon honnête de savoir s'il est bon.

- **Les prédictions :** [le dossier `predictions/`](predictions/). Pour chaque gala, c'est le dernier fichier en ligne à temps qui compte.
- **Les scores :** [SCORES.md](SCORES.md)
- **Les règles, écrites d'avance :** [REGLES.md](REGLES.md)

## À quoi s'attendre

Le but : 70 % de bons choix quand le modèle est sûr à 65 % ou plus.

Avant ce journal, le modèle a été testé une fois sur 424 combats de 2026 qu'il n'avait jamais vus :

| Quels combats | Combien | Bons choix du modèle | Bons choix du favori des cotes |
|---|---|---|---|
| Tous | 424 | 65,1 % | |
| Tous ceux qui ont des cotes | 387 | 66,4 % | 70,4 % |
| Sûr à 61,5 % ou plus (le seuil prévu) | 233 | 69,5 % | |
| Sûr à 65 % ou plus | 179 | 71,5 % | |
| Sûr à 65 % ou plus, avec des cotes | 169 | 73,4 % | 74,6 % |

Au seuil prévu, le but n'était pas atteint. Le seuil de 65 % a été choisi après avoir vu ces résultats, ce qui l'avantage. Et le modèle ne bat pas les cotes : sur leurs 169 combats les plus sûrs à elles (pas les mêmes que dans le tableau), leur favori gagne 78,1 % du temps. Le vrai test, c'est ce journal.

## Vérifier soi-même

Ce dépôt était déjà public à la première mise en ligne. GitHub note l'heure de chaque mise en ligne, et l'auteur du dépôt ne peut pas la changer. On la voit avec le lien **Activity**, à droite de la liste des fichiers.

Le programme `verifier.py` relit toute l'histoire du dépôt et compare l'heure de mise en ligne de chaque prédiction avec la limite : la veille du gala à midi, heure UTC (celle de Londres en hiver). Il signale une prédiction changée, effacée ou arrivée trop tard.

Tu peux copier ce dépôt pour l'essayer. Il faut seulement Git et Python 3.9 ou plus récent. Sur Mac et Linux, écris `python3` au lieu de `python`.

```bash
git clone https://github.com/nuggetmaster67/journal-ufc
```

```bash
cd journal-ufc
```

```bash
python verifier.py --github nuggetmaster67/journal-ufc
```

GitHub refait ce contrôle à chaque mise en ligne (onglet **Actions**, qui garde les résultats 90 jours). Mais c'est l'auteur qui règle ce contrôle-là : pour être sûr, lance le programme toi-même.

### Ce que le programme ne peut pas voir

- **Qui a fait la prédiction.** Le code du modèle est privé, et son empreinte est écrite par l'auteur. Le programme vérifie qu'elle ne change pas. Il ne peut pas prouver que les prédictions viennent du modèle, et pas des cotes.
- **La vérité.** Les dates des galas, les gagnants et les combats « annulés » sont écrits par l'auteur. S'il oublie un gala au complet, ou s'il ajoute un combat qui n'est pas de l'UFC, le programme ne le voit pas non plus. Compare `resultats/` avec UFCStats ou Wikipédia.
- **Les totaux des cotes.** Eux aussi sont écrits par l'auteur, et leur source ne permet pas de recopier les cotes ici.
- **Ce qu'il y a en dehors de ce dépôt.** GitHub montre seulement pendant 30 jours qu'un dépôt privé est devenu public. Et il ne montre pas si l'auteur a un autre dépôt, privé, avec d'autres prédictions. Le plus sûr : fais ta copie avant un gala, et compare après.
- **Ses propres changements.** `verifier.py` peut être corrigé pendant l'année. Une ligne « À SAVOIR » le dit, mais une nouvelle version pourrait la cacher. Sur GitHub, ouvre `verifier.py`, puis **History** : tous ses changements y sont.

## Les fichiers

| Où | Quoi |
|---|---|
| `predictions/` | Les prédictions : une version à lire (`.md`) et une version complète (`.csv`), celle qui compte. `journal.csv` garde l'empreinte de chaque `.csv` : un code calculé à partir du contenu, qui change si un seul caractère change. |
| `comparaisons/` | Les mêmes combats, vus par des méthodes simples |
| `resultats/` | Ce qui est vraiment arrivé, avec les mêmes mots que plus bas (`ko`, `R1`…). Ce dossier apparaîtra après le premier gala. |

Dans la version à lire, l'étoile ★ marque les combats où le modèle est sûr à 61,5 % ou plus : c'est l'ancien seuil. Le test officiel commence à 65 %, d'après le chiffre exact du `.csv`.

Dans les `.csv`, `A` et `B` sont les deux combattants, placés au hasard. `choix` est notre choix, et `confiance` sa chance de gagner selon le modèle. Ces colonnes sont des chances entre 0 et 1 :

| Colonne | La chance que… |
|---|---|
| `p_m2`, `p_elo`, `p_m1` | A gagne, selon le modèle, Elo ou l'ancien modèle |
| `A\|ko`, `A\|soum`, `A\|dec`, `A\|autre` | A gagne par KO, par soumission, par décision (aux points) ou autrement. Même chose pour B. |
| `manière\|ko`… | le combat finisse comme ça, peu importe qui gagne |
| `round\|R1`… `round\|limite` | le combat finisse à ce round, ou se rende à la limite |

Dans `comparaisons/`, `manière|…` et `round|…` sont les fréquences du passé, sans regarder qui se bat.

## Le modèle

Il apprend des combats passés : statistiques de l'UFC, carrière avant l'UFC, force des adversaires, âge, taille, forme récente. Il n'utilise aucune cote, aucune vidéo et aucun avis d'expert. Dans les fichiers, il s'appelle « module 2 », et l'ancien modèle « module 1 ».

Ses données ne sont pas ici, parce qu'une des sources n'a pas de licence qui permette de la recopier. Son code reste privé pour l'instant. S'il devient public un jour, l'empreinte du programme et la version des données, écrites dans `journal.csv`, permettront de refaire chaque fichier, avec la liste des noms corrigés à la main.

Sources : [scrape_ufc_stats](https://github.com/Greco1899/scrape_ufc_stats) pour les statistiques (UFCStats), et [rsobel31-sudo/MMA](https://github.com/rsobel31-sudo/MMA) pour les carrières (Sherdog), les affiches (Wikipédia en anglais) et les cotes (BestFightOdds, à la fermeture, donc juste avant le combat).

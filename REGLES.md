# Les règles

Écrites avant le premier combat prédit (16 janvier 2027). Elles ne changent plus après le 15 janvier 2027 à midi, heure UTC : `verifier.py` le surveille. Si ce programme et ces règles se contredisent, ce sont les règles qui comptent.

## 1. Avant le combat

Une prédiction compte si elle est en ligne dans ce dépôt, sur la branche `main`, au plus tard **la veille du gala à midi, heure UTC** (celle de Londres en hiver). L'heure qui compte est celle que GitHub a notée, pas la date écrite par l'auteur. C'est le fichier `.csv` qui compte ; le `.md` du même nom dit la même chose, en plus facile à lire.

La date du gala est celle de la colonne `date` de nos fichiers. Si un gala est retardé de trois jours ou moins, il reste le même gala : ses combats comptent, et leurs résultats s'écrivent à la date prédite. S'il est avancé, il faut un nouveau fichier, en ligne à temps pour la nouvelle date.

## 2. Un seul fichier compte par gala

Dans `predictions/` et `comparaisons/`, on ajoute des fichiers, on n'en change aucun. Avant chaque gala, un nouveau fichier peut arriver, avec les affiches et les résultats les plus récents. Pour un gala, **seul le dernier fichier en ligne avant la limite compte**, au complet. Les anciens restent là, mais ils ne comptent plus pour ce gala. Si un combat, ou même tout le gala, n'est plus dans le dernier fichier, il n'est plus prédit. Si deux fichiers arrivent dans le même envoi, c'est celui dont le nom est le plus récent. Si un gala déplacé est prédit à deux dates, c'est encore le fichier le plus récent qui compte, et l'ancienne date est écrite « reporté ».

`journal.csv` est la seule exception : il gagne une ligne à chaque nouveau fichier.

## 3. Quels combats comptent

- Un combat compte s'il fait partie d'un gala de l'UFC, s'il oppose les deux combattants prédits et s'il a un gagnant. Si la catégorie ou le nombre de rounds change, il compte quand même. (Dans les fichiers `.md`, « modifié » veut dire : adversaire remplacé.)
- Un combat annulé, reporté de plus de trois jours, nul (égalité) ou sans décision (« no contest » : arrêté sans gagnant) ne compte pas. Il reste écrit dans `resultats/`.
- Tous les galas de l'UFC sont prédits. Un combat ou un gala qu'on n'a pas prédit à temps est écrit quand même dans `resultats/`, et `SCORES.md` dit combien il y en a.
- Les résultats viennent d'UFCStats. On garde ceux annoncés le soir du gala. Un changement plus tard (appel, test antidopage) ne change pas le score.
- Ils sont écrits dans la semaine qui suit le gala. Après, `verifier.py` signale chaque combat de 2027 qui était prédit et qui n'a pas de résultat.

## 4. Le test officiel

**Quand le modèle est sûr à 65 % ou plus, a-t-il raison au moins 70 % du temps ?**

On regarde la colonne `confiance` du `.csv` : 0,65 ou plus. Il y a un seul verdict, sur tous les galas de 2027, une fois le dernier terminé. C'est la première ligne vraie, sans rien arrondir :

1. **pas assez de combats** : moins de 100 combats comptés à 0,65 ou plus ;
2. **prouvé** : même le bas de la marge d'erreur à 95 % (intervalle de Wilson) est à 70 % ou plus ;
3. **atteint** : au moins 70 % de bons choix ;
4. **pas atteint** : moins de 70 %.

## 5. Les comparaisons

Toujours sur les mêmes combats (tous ceux qui comptent, sûrs ou pas), on compare le modèle à quatre méthodes :

- pile ou face ;
- Elo, une note qui monte quand on gagne et qui descend quand on perd ;
- l'ancien modèle (« module 1 ») ;
- le favori des cotes à la fermeture, c'est-à-dire juste avant le combat.

Elo et l'ancien modèle sont écrits d'avance dans `comparaisons/`. Les cotes arrivent après : celles de BestFightOdds, au milieu de leur fourchette, sans la marge des sites de paris. On publie seulement leur total par gala, parce que leur source ne permet pas de les recopier.

Battre une méthode, c'est annoncer des chances plus justes qu'elle, et assez pour que ce ne soit pas un coup de chance. On le mesure avec la log loss, une note d'erreur : -ln(la chance donnée à ce qui est vraiment arrivé), en moyenne. Plus elle est petite, mieux c'est. Une chance plus petite que 0,0001 compte comme 0,0001. `verifier.py` calcule l'écart entre les deux notes et sa marge à 95 %, en retirant au hasard des soirées entières. Est-ce qu'on bat la méthode ?

- **oui** : toute la marge est de notre côté de zéro ;
- **non** : toute la marge est de l'autre côté, donc c'est elle qui nous bat ;
- **pas clair** : la marge contient zéro ;
- **trop tôt** : moins de 20 galas.

Tant que ce n'est pas « oui », on ne dit pas qu'on la bat. Les bons choix sont montrés aussi. Une méthode qui dit 50 % exactement a un demi bon choix. Notre modèle, lui, écrit toujours un choix : à 50 %, c'est ce choix qui compte.

## 6. La manière et le round

Ils sont notés aussi, sans verdict. On les compare aux fréquences du passé dans la même catégorie de poids et, pour le round, avec le même nombre de rounds prévus.

- **KO** : tout ce qu'UFCStats appelle « KO/TKO » (KO, arrêt par l'arbitre ou par le coin, blessure).
- **Soumission**.
- **Décision** : aux points, même si le combat s'arrête avant la fin (décision technique). Pour le round, elle compte comme « à la limite ».
- **Autre** : arrêt du médecin, disqualification et tout le reste.

## 7. Le même modèle toute l'année

Le programme et ses réglages sont gelés. Seules ses données avancent, avec les nouveaux résultats. Un nom écrit autrement sur une affiche peut aussi être corrigé à la main, avant la prédiction. Pour chaque fichier, `journal.csv` garde l'empreinte du programme, la même toute l'année, et la version exacte des données. Un autre modèle, par exemple avec la vidéo, aurait son propre dossier et ne remplacerait pas celui-ci.

## 8. Pas de paris

Ce journal mesure un modèle. Ce n'est pas un conseil de pari.

## Ce qu'on attend, écrit d'avance

Si les pourcentages du modèle sont justes, le premier fichier (73 combats) devrait donner environ 46 bons choix. Sur les 26 combats où il est sûr à 65 % ou plus, il devrait en réussir environ 19. C'est trop peu pour conclure.

Sur toute l'année, on attend environ 200 combats à 65 % ou plus. Si les pourcentages sont justes, le test a environ 9 chances sur 10 d'être au moins « atteint », et 2 sur 10 d'être « prouvé » : il faudrait 153 bons choix sur 200. Le hasard compte aussi dans l'autre sens. Un modèle qui vaut seulement 67 % serait quand même « atteint » environ 1 fois sur 5.

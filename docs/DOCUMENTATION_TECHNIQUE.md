# Documentation technique

## Architecture
    main.py                 démarrage, journal, instance unique, sauvegarde
    cyber208/core/db.py     SQLite (WAL), schéma, reprise, sauvegarde (10 conservées)
    cyber208/core/config.py paramètres, mot de passe PBKDF2
    cyber208/core/titles.py analyse des noms de fichiers
    cyber208/core/library.py indexation incrémentale, recherche, séries, doublons
    cyber208/core/copier.py préparation, copie, SHA-256, pause, annulation, reprise
    cyber208/core/devices.py volumes (psutil)
    cyber208/core/instant.py recherche instantanée en mémoire (syntaxe type Everything)
    cyber208/core/folders.py transfert de dossiers complets, exclusions de sécurité
    cyber208/ui/            interface PySide6
Le paquet `core` ne dépend pas de Qt : il peut alimenter plus tard un serveur multi-postes.

## Données
`%LOCALAPPDATA%\CYBER208\MediaTransferPro\` : base, journal, sauvegardes. La base est créée au
premier lancement. Variable `CYBER208_DATA` pour changer d'emplacement.
Restauration : fermer l'application, supprimer `cyber208.db-wal` et `cyber208.db-shm`, puis copier une
sauvegarde sur `cyber208.db`.

## Garanties de copie et limites
- Écriture dans `*.c208part`, fsync, relecture SHA-256, puis renommage.
- La relecture peut être servie par le cache de Windows : elle ne prouve pas l'état physique du support.
- Un fichier existant différent n'est jamais écrasé : la copie est renommée « (2) ».
- Le mot de passe protège l'écran Paramètres, pas la base contre un utilisateur Windows.
- MTP non pris en charge.

## Recherche rapide et dossiers (version 1.1.0, 29/12/2026)
- Porte sur les vidéos indexées et leurs dossiers, dans les emplacements autorisés.
- Contrairement à Everything, la table NTFS n'est pas lue directement : le premier parcours d'un
  disque est plus long. L'index est actualisé au démarrage puis toutes les 5 minutes.
- Un dossier transféré garde ses fichiers non vidéo ; programmes, scripts, raccourcis et fichiers
  système sont exclus. Un lecteur entier ne peut pas être transféré.

## Tests et construction
`python -m pytest -q`, puis sous Windows `packaging\build.bat` (Python 3.12+, Inno Setup 6).

## État de la version 1.0.0 (28/12/2026)
Vérifié sous Linux : 15 tests automatisés et un parcours des écrans avec des fichiers fictifs.
À faire sur Windows : lancer `packaging\build.bat`, puis essayer une vraie clé USB (détection,
transfert, débranchement en cours de copie) et un fichier de plus de 4 Go sur FAT32.
Non réalisé : transfert MTP vers un téléphone.

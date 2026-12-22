# Minecraft Dungeons Modding Tools

Programmes pour modder Minecraft Dungeons (UE 4.22) :

1. **UassetConverter** (C#) — convertit des fichiers `.uasset` en `.json` (format UAssetAPI)
2. **enchantments_manager.py** (Python) — ajoute / supprime des enchantements sur des mobs
3. **remove_item_drops.py** (Python) — supprime le drop d'items à la mort des mobs

---

## 1. UassetConverter — .uasset → .json

Convertit récursivement tous les `.uasset` d'un dossier en `.json`, en préservant
l'arborescence. Gère les dossiers de plus de 100 fichiers.

### Prérequis

- [.NET 8 SDK](https://dotnet.microsoft.com/download) ou plus récent

### Compilation

```bash
cd UassetConverter
dotnet build -c Release
```

L'exécutable se trouve dans `bin/Release/net8.0/UassetConverter`.

### Utilisation

```bash
UassetConverter <dossier_entree> <dossier_sortie> [version_ue]
```

- `dossier_entree` : dossier contenant les `.uasset` (recherche récursive)
- `dossier_sortie` : dossier où écrire les `.json` (arborescence conservée)
- `version_ue` : version Unreal Engine, **défaut : 4.22**

### Exemples

```bash
# Convertir un dossier de textures (UE 4.22 par defaut)
UassetConverter ../Textures ../json_output

# Convertir des Blueprints en precisant la version
UassetConverter ../Blueprints ../json_output 4.22
```

---

## 2. enchantments_manager.py — gestion des enchantements

Ajoute ou supprime des enchantements sur un ou plusieurs mobs, à partir du JSON
exporté par UAssetAPI. Basé sur le script exemple `add_enchantments.py`.

### Prérequis

- Python 3.8+ (aucune dépendance externe)

### Utilisation

```bash
python enchantments_manager.py <entrees...> [options]
```

 Les entrées peuvent être des fichiers `.json` **et/ou des dossiers** (tous les
 `.json` du dossier et de ses sous-dossiers seront traités).

### Options

| Option | Description |
|--------|-------------|
| `-e NOM[:NIVEAU]` | Ajoute ou modifie un enchantement (répétable). Niveau défaut : 3 |
| `-x NOM` | Supprime un enchantement (répétable) |
| `-o SORTIE` | Fichier de sortie (1 entrée) ou dossier de sortie (plusieurs) |
| `--info` | Liste les composants SCS déjà présents et quitte |
| `--list-enchantments` | Liste les enchantements valides et quitte |
| `--enchantments-file F` | Base des enchantements valides (défaut : `enchantments.txt` à côté du script) |
| `--mob-list F` | Liste des blueprints de mobs modifiables (défaut : `mob_blueprints.txt` à côté du script) |
| `--strict` | Erreur au lieu d'ignorer les blueprints hors liste |

Les noms sont validés contre la base `enchantments.txt` (154 dossiers, jeu de base
+ DLC3 à DLC6), chargée depuis le dossier du script (surchargeable avec
`--enchantments-file`). Trois façons de désigner un enchantement :

- **nom court** : `Quick`, `WindImmunity`, ... — le package est déduit
  `<dossier>/BP_<Nom>`, quel que soit le dossier parent (`/Game/Components/...`
  ou `/Game/Content_DLCx/Components/...`).
- **chemin du dossier** : `/Game/Content_DLC4/Components/Enchantments/Reckless`.
- **chemin du package** : `/Game/Components/Enchantments/Quick/BP_Quick_C`
  (à utiliser si le Blueprint porte un nom différent de son dossier).

Erreurs leveragees :
- nom inconnu ou dossier hors base → `enchantement invalide` ;
- nom court désignant plusieurs dossiers (ex. `Backstabber`, présent dans le
  jeu de base **et** en DLC6) → `enchantement ambigu`, avec les chemins complets
  à utiliser.

`--list-enchantments` affiche la liste complète des noms valides et des packages.
`--enchantments-file CHEMIN` utilise une base personnalisée.

### Filtre des blueprints de mobs

Seuls les blueprints listés dans `mob_blueprints.txt` (62 mobs, surchargeable avec
`--mob-list CHEMIN`) sont modifiés. Le blueprint est identifié par le nom du
fichier JSON, sans extension ni suffixe `_enchanted`.

- Fichier hors liste → **ignoré** avec un message, aucun fichier de sortie créé ;
- `--strict` → le même cas **fait planter** le programme avec une erreur ;
- `--info` (lecture seule) n'est pas filtré ;
- un résumé `X fichier(s) modifié(s), Y ignoré(s)` est affiché en fin de lot.

### Exemples

```bash
# Ajouter un enchantement (niveau 3)
python enchantments_manager.py BP_CreeperBtCharacter.json -e Quick:3

# Ajouter plusieurs enchantements
python enchantments_manager.py BP_CreeperBtCharacter.json -e Quick:3 -e Freezing:2

# Supprimer un enchantement
python enchantments_manager.py mob.json -x Quick

# Ajouter ET supprimer en une passe
python enchantments_manager.py mob.json -e Quick:2 -x Freezing

# Plusieurs mobs d'un coup (-o = dossier de sortie)
python enchantments_manager.py BP_A.json BP_B.json -e Quick:2 -o sortie/

# Traiter tout un dossier de JSON
python enchantments_manager.py ./json_mobs/ -e Quick:3 -o sortie/

# Lister les composants déjà présents
python enchantments_manager.py BP_BarrageCharacter.json --info
```

### Sorties

Par défaut, le fichier modifié est écrit à côté de l'original avec le suffixe
`_enchanted.json`. Avec `-o` :
- 1 entrée + `-o fichier.json` → écrit dans `fichier.json`
- `-o dossier/` (dossier existant ou non) → écrit dans `dossier/`, **en préservant
  l'arborescence** relative à chaque dossier d'entrée (les sous-dossiers sont
  recréés) ; avec plusieurs fichiers passés directement, ils sont écrits à plat

---

## Workflow typique

```bash
# 1. Extraire les .uasset du jeu (avec votre outil preferred, ex. UE4 packet tool)
# 2. Convertir en JSON
cd UassetConverter && dotnet run -- ../extracted_Pak ../json_out 4.22

# 3. Modifier les enchantements des mobs
cd ..
python enchantments_manager.py ./json_out/Actors/ -e Quick:3 -e Freezing:2 -o ./json_modified/

# 4. Re-importper les JSON en .uasset avec UAssetGUI / UAssetAPI (non inclus)
```

> **Note** : la reconversion `.json` → `.uasset` doit être faite avec UAssetGUI
> ou un programme UAssetAPI (non fourni ici). Les JSON produits sont au format
> natif UAssetAPI, compatibles avec cet outillage.

---

## 3. remove_item_drops.py — suppression du drop d'items à la mort

Supprime le drop d'items à la mort des mobs, à partir du JSON exporté par
UAssetAPI. Deux mécanismes sont traités :

- **Composants de drop ajoutés par le blueprint via son SCS** (ex. le nœud
  `LootTableItemDrop`) : le nœud SCS, son template et sa variable sont
  **supprimés**, avec réindexation complète des exports. Un template référencé
  par les Records d'héritage n'est jamais supprimé.
- **Composants de drop hérités du parent** (GearDrop, RollingDrop, ...) :
  leurs propriétés sont **neutralisées** — `LootTable` vidée, `bEnableDrops=False`,
  `IncludeUniques=False`, `RarityChanceCategory=Unset` (uniquement les
  propriétés présentes).

### Utilisation

```bash
python remove_item_drops.py <entrees...> [options]
```

Les entrées peuvent être des fichiers `.json` **et/ou des dossiers** ; quand
`-o` désigne un dossier, **l'arborescence est préservée**.

| Option | Description |
|--------|-------------|
| `-o SORTIE` | Fichier de sortie (1 entrée) ou dossier de sortie |
| `--info` | Liste les composants de drop détectés et quitte |
| `--properties-only` | Neutralise les propriétés sans supprimer les nœuds SCS |

Par défaut, le fichier modifié est écrit avec le suffixe `_no_drops.json`.
Si aucun composant de drop n'est détecté, le fichier est ignoré (aucune sortie).

### Exemples

```bash
# Un fichier
python remove_item_drops.py BP_MooShroomAncientCharacter.json

# Plusieurs fichiers
python remove_item_drops.py BP_A.json BP_B.json -o sortie/

# Tout un dossier, arborescence préservée
python remove_item_drops.py ./json_mobs/ -o sortie/

# Neutraliser les propriétés seulement (SCS intact)
python remove_item_drops.py mob.json --properties-only
```

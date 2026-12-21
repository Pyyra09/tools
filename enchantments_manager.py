#!/usr/bin/env python3
"""Ajoute ou supprime des enchantements sur un ou plusieurs mobs de Minecraft Dungeons.

Travaille sur le JSON exporte par UAssetAPI / UAssetGUI (UE 4.22) d'un
Blueprint de mob (BP_xxxCharacter). Chaque enchantement est un composant
Blueprint (noeud SCS), exactement comme dans BP_BarrageCharacter.

Les noms d'enchantements sont valides contre la base `enchantments.txt`
(a cote de ce script, surchargeable avec --enchantments-file). Cette base
recense les dossiers d'enchantements du jeu de base et des DLC (Content_DLC3
a Content_DLC6), car tous n'ont pas le meme chemin racine.

Un enchantement peut etre designe de trois manieres :
  - nom court        : Quick, Freezing, WindImmunity, ...
  - chemin du dossier : /Game/Content_DLC3/Components/Enchantments/WindImmunity
  - chemin du package : /Game/Components/Enchantments/Quick/BP_Quick_C

Le package Blueprint est deduit du dossier : <dossier>/BP_<NomDuDossier>.
Si le Blueprint d'un dossier porte un nom different, donnez le chemin complet
du package. Un nom court qui designate plusieurs dossiers (ex : Backstabber,
present dans le jeu de base et dans DLC6) est refuse : utilisez le chemin
complet. Tout nom inconnu leve une erreur ; --list-enchantments affiche la
liste des noms valides.

Exemples
--------
  # ajouter un enchantement, niveau 3
  python enchantments_manager.py BP_CreeperBtCharacter.json -e Quick:3

  # ajouter plusieurs enchantements, y compris un enchantement de DLC
  python enchantments_manager.py mob.json -e Quick:3 -e WindImmunity:2

  # chemin complet d'un dossier d'enchantement
  python enchantments_manager.py mob.json -e /Game/Content_DLC4/Components/Enchantments/Reckless:2

  # chemin complet du package (suffixe _C tolere)
  python enchantments_manager.py mob.json -e /Game/Components/Enchantments/Quick/BP_Quick_C:3

  # supprimer un enchantement
  python enchantments_manager.py BP_CreeperBtCharacter.json -x Quick

  # ajouter ET supprimer en une passe
  python enchantments_manager.py mob.json -e Quick:2 -x Freezing

  # plusieurs mobs d'un coup (-o = dossier de sortie)
  python enchantments_manager.py BP_A.json BP_B.json -e Quick:2 -o sortie/

  # traiter tout un dossier de JSON (arborescence preservee dans -o)
  python enchantments_manager.py ./json_mobs/ -e Quick:3 -o sortie/

  # voir les composants (dont les enchantements) deja presents
  python enchantments_manager.py BP_BarrageCharacter.json --info

  # lister les enchantements valides
  python enchantments_manager.py --list-enchantments

Format de -e :  <Nom | chemin>[:niveau]     (niveau par defaut : 3)
Format de -x :  <Nom | chemin>
Si l'enchantement est deja present, seul son niveau est modifie (avec -e).

Filtre de blueprints
--------------------
Seuls les blueprints de mobs listinges dans `mob_blueprints.txt` (a cote de ce
script, surchargeable avec --mob-list) sont modifies. Le nom du blueprint est
deduce du nom du fichier JSON, sans extension et sans suffixe _enchanted.
Les fichiers hors liste sont ignores avec un message ; --strict transforme
l'ignore en erreur. Le filtre ne s'applique pas a --info (lecture seule).
Un resume "X fichier(s) modifie(s), Y ignore(s)" est affiche en fin de lot.

Sortie
------
Sans -o, le fichier modifie est ecrit a cote de l'original avec le suffixe
_enchanted.json. Si -o designe un dossier, l'arborescence relative a chaque
dossier d'entree est preservee (les sous-dossiers sont recrees) ; si une seule
entree est fournie et que -o designe un fichier .json, celui-ci est utilisé
tel quel.
"""
import argparse
import json
import os
import re
import sys
import uuid

ZERO_GUID = "{00000000-0000-0000-0000-000000000000}"
DEP_KEYS = ("SerializationBeforeSerializationDependencies",
            "CreateBeforeSerializationDependencies",
            "SerializationBeforeCreateDependencies",
            "CreateBeforeCreateDependencies")
OBJ = "UAssetAPI.PropertyTypes.Objects."
DEFAULT_DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "enchantments.txt")
DEFAULT_MOB_LIST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mob_blueprints.txt")


# ------------------------------------------------------------------ utilitaires
def die(msg):
    sys.exit(f"ERREUR : {msg}")


# ------------------------------------------------------------------ base d'enchantements
def load_enchantment_db(path):
    """Charge la liste des dossiers d'enchantements valides : {dossier: nom}."""
    if not os.path.isfile(path):
        die(f"base d'enchantements introuvable : {path}\n"
            "Utilisez --enchantments-file pour indiquer son chemin.")
    db = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            db[line] = line.rsplit("/", 1)[1]
    if not db:
        die(f"base d'enchantements vide : {path}")
    return db


def resolve_package(token, db):
    """Résout un nom court, un dossier ou un package en (package, dossier).

    Lève une erreur si le nom est inconnu ou ambigu.
    """
    t = token[:-2] if token.endswith("_C") else token
    if t.startswith("/"):
        last = t.rsplit("/", 1)[1]
        if last.startswith("BP_"):
            dossier, bp = t.rsplit("/", 1)[0], last
        else:
            dossier, bp = t, "BP_" + last
        if dossier not in db:
            die(f"enchantement invalide : '{dossier}' ne figure pas dans la base "
                "des enchantements connus (voir --list-enchantments)")
        return f"{dossier}/{bp}", dossier
    matches = sorted(d for d, name in db.items() if name == t)
    if not matches:
        die(f"enchantement invalide : '{t}' (voir --list-enchantments pour la liste valide)")
    if len(matches) > 1:
        opts = "\n".join(f"  {m}/BP_{db[m]}" for m in matches)
        die(f"enchantement ambigu : '{t}' designe plusieurs dossiers. "
            f"Utilisez le chemin complet du package :\n{opts}")
    dossier = matches[0]
    return f"{dossier}/BP_{db[dossier]}", dossier


def parse_enchant(spec, db):
    """'Quick:3' | '/Game/.../BP_Quick_C:2'  ->  (package, classe, variable, niveau)"""
    token, _, lvl = spec.partition(":")
    try:
        level = int(lvl) if lvl else 3
    except ValueError:
        die(f"niveau invalide dans '{spec}'")
    pkg, _ = resolve_package(token.strip(), db)
    base = pkg.rsplit("/", 1)[1]
    return pkg, base + "_C", base, level


def parse_remove(spec, db):
    """'Quick' | '/Game/.../BP_Quick_C'  ->  (package, classe, variable)"""
    pkg, _ = resolve_package(spec.strip(), db)
    base = pkg.rsplit("/", 1)[1]
    return pkg, base + "_C", base


# ------------------------------------------------------------------ liste des mobs autorises
def load_mob_list(path):
    """Charge l'ensemble des noms de blueprints de mobs autorises au modifying."""
    if not os.path.isfile(path):
        die(f"liste des mobs introuvable : {path}\n"
            "Utilisez --mob-list pour indiquer son chemin.")
    mobs = set()
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            mobs.add(line)
    if not mobs:
        die(f"liste des mobs vide : {path}")
    return mobs


def blueprint_name(path):
    """Nom du blueprint déduit du fichier JSON (suffixe _enchanted toléré)."""
    name = os.path.splitext(os.path.basename(path))[0]
    while name.endswith("_enchanted"):
        name = name[:-len("_enchanted")]
    return name


def prop(kind, name, value):
    return {"$type": f"{OBJ}{kind}, UAssetAPI", "Name": name, "ArrayIndex": 0,
            "PropertyGuid": None, "IsZero": False, "PropertyTagFlags": "None",
            "PropertyTypeName": None, "PropertyTagExtensions": "NoExtension",
            "Value": value}


def guid_struct(name, guid):
    inner = prop("X", name, guid)
    inner["$type"] = "UAssetAPI.PropertyTypes.Structs.GuidPropertyData, UAssetAPI"
    return {"$type": "UAssetAPI.PropertyTypes.Structs.StructPropertyData, UAssetAPI",
            "StructType": "Guid", "SerializeNone": True, "StructGUID": ZERO_GUID,
            "SerializationControl": "NoExtension", "Operation": "None",
            "Name": name, "ArrayIndex": 0, "PropertyGuid": None, "IsZero": False,
            "PropertyTagFlags": "None", "PropertyTypeName": None,
            "PropertyTagExtensions": "NoExtension", "Value": [inner]}


def make_export(kind, name, outer, class_i, tmpl_i, flags, data=None,
                sbs=(), cbs=(), sbc=(), cbc=()):
    return {"$type": f"UAssetAPI.ExportTypes.{kind}, UAssetAPI",
         "Data": data or [], "ObjectGuid": None,
         "SerializationControl": "NoExtension", "Operation": "None",
         "HasLeadingFourNullBytes": False, "ObjectName": name,
         "OuterIndex": outer, "ClassIndex": class_i, "SuperIndex": 0,
         "TemplateIndex": tmpl_i, "ObjectFlags": flags,
         "SerialSize": 0, "SerialOffset": 0,
         "ScriptSerializationStartOffset": 0, "ScriptSerializationEndOffset": 0,
         "bForcedExport": False, "bNotForClient": False, "bNotForServer": False,
         "PackageGuid": ZERO_GUID, "IsInheritedInstance": False,
         "PackageFlags": "PKG_None", "bNotAlwaysLoadedForEditorGame": False,
         "bIsAsset": False, "GeneratePublicHash": False,
         "SerializationBeforeSerializationDependencies": list(sbs),
         "CreateBeforeSerializationDependencies": list(cbs),
         "SerializationBeforeCreateDependencies": list(sbc),
         "CreateBeforeCreateDependencies": list(cbc), "Extras": ""}


def validate(a):
    E, I = a["Exports"], a["Imports"]

    def ok(v):
        return v == 0 or (v > 0 and v <= len(E)) or (v < 0 and -v <= len(I))

    for n, e in enumerate(E, 1):
        for k in ("OuterIndex", "ClassIndex", "SuperIndex", "TemplateIndex"):
            if not ok(e[k]):
                die(f"export {n} ({e['ObjectName']}) : {k}={e[k]} hors limites")
        for k in DEP_KEYS:
            for v in e[k]:
                if not ok(v):
                    die(f"export {n} ({e['ObjectName']}) : {k} contient {v}")
    for n, i in enumerate(I, 1):
        if not ok(i["OuterIndex"]):
            die(f"import {n} ({i['ObjectName']}) : OuterIndex invalide")


def names_used(obj, out):
    """Collecte les FName utilises dans un export / import / sous-structure."""
    if isinstance(obj, dict):
        t = obj.get("$type", "")
        m = re.search(r"\.(\w+)PropertyData, UAssetAPI$", t)
        if m and m.group(1) not in ("Guid", "Vector", "Rotator"):
            out.add(m.group(1) + "Property")
        if "Name" in obj and isinstance(obj["Name"], str):
            out.add(obj["Name"])
        if obj.get("StructType"):
            out.add(obj["StructType"])
        if t.endswith("NamePropertyData, UAssetAPI") and isinstance(obj.get("Value"), str):
            out.add(obj["Value"])
        for k, v in obj.items():
            if k != "Value" or isinstance(v, (list, dict)):
                names_used(v, out)
    elif isinstance(obj, list):
        for x in obj:
            names_used(x, out)


# ------------------------------------------------------------------ coeur
class MobEditor:
    def __init__(self, src, db):
        self.src = src
        self.db = db
        with open(src, encoding="utf-8-sig") as f:
            self.a = json.load(f)
        self.exports = self.a["Exports"]
        self.imports = self.a["Imports"]

        self.class_idx = next((i + 1 for i, e in enumerate(self.exports)
                               if e["$type"].endswith("ClassExport, UAssetAPI")), None)
        if self.class_idx is None:
            die(f"{src} : aucun ClassExport (ce n'est pas un Blueprint ?)")
        self.class_exp = self.exports[self.class_idx - 1]
        self.scs_idx = next((d["Value"] for d in self.class_exp["Data"]
                             if d["Name"] == "SimpleConstructionScript" and d["Value"] > 0), None)
        if self.scs_idx is None:
            die(f"{src} : pas de SimpleConstructionScript. Ce mob n'ajoute aucun "
                "composant lui-meme ; il faudrait en creer un (non gere).")
        self.scs_exp = self.exports[self.scs_idx - 1]

    def imp_name(self, i):
        return self.imports[-i - 1]["ObjectName"] if i < 0 else self.exports[i - 1]["ObjectName"]

    def scs_nodes(self):
        """[(index export noeud, nom variable, index template, index classe)]"""
        res = []
        for d in self.scs_exp["Data"]:
            if d["Name"] == "AllNodes":
                for it in d["Value"]:
                    n = self.exports[it["Value"] - 1]
                    dd = {x["Name"]: x for x in n["Data"]}
                    res.append((it["Value"], dd["InternalVariableName"]["Value"],
                                dd["ComponentTemplate"]["Value"], dd["ComponentClass"]["Value"]))
        return res

    def info(self):
        print(f"== {self.src}")
        for idx, var, tmpl, cls in self.scs_nodes():
            lvl = next((d["Value"] for d in self.exports[tmpl - 1]["Data"] if d["Name"] == "Level"), None)
            print(f"  noeud {idx:>3}  {var:<28} {self.imp_name(cls)}" + (f"  Level={lvl}" if lvl is not None else ""))

    # ---------------------------------------------------------- imports
    def get_or_add_import(self, obj, outer, cpkg, cname):
        for i, im in enumerate(self.imports):
            if (im["ObjectName"], im["OuterIndex"], im["ClassName"]) == (obj, outer, cname):
                return -(i + 1)
        self.imports.append({"$type": "UAssetAPI.Import, UAssetAPI", "ObjectName": obj,
                        "OuterIndex": outer, "ClassPackage": cpkg, "ClassName": cname,
                        "PackageName": None, "bImportOptional": False})
        return -len(self.imports)

    def package(self, name):
        return self.get_or_add_import(name, 0, "/Script/CoreUObject", "Package")

    # ---------------------------------------------------------- ajout
    def add_enchant(self, spec):
        pkg, cls, var, level = parse_enchant(spec, self.db)

        existing = [n for n in self.scs_nodes() if n[1] == var]
        if existing:
            tmpl = self.exports[existing[0][2] - 1]
            for d in tmpl["Data"]:
                if d["Name"] == "Level":
                    d["Value"] = level
                    break
            else:
                tmpl["Data"].append(prop("IntPropertyData", "Level", level))
            print(f"  {var} deja present -> Level = {level}")
            return
        if any(e["ObjectName"] == var for e in self.exports):
            die(f"un export nomme '{var}' existe deja dans {self.src}")

        n_imports0, n_exports0 = len(self.imports), len(self.exports)

        core, engine = self.package("/Script/CoreUObject"), self.package("/Script/Engine")
        objprop_cls = self.get_or_add_import("ObjectProperty", core, "/Script/CoreUObject", "Class")
        objprop_def = self.get_or_add_import("Default__ObjectProperty", core, "/Script/CoreUObject", "ObjectProperty")
        scsnode_cls = self.get_or_add_import("SCS_Node", engine, "/Script/CoreUObject", "Class")
        scsnode_def = self.get_or_add_import("Default__SCS_Node", engine, "/Script/Engine", "SCS_Node")

        pkg_i = self.package(pkg)
        cls_i = self.get_or_add_import(cls, pkg_i, "/Script/Engine", "BlueprintGeneratedClass")
        cdo_i = self.get_or_add_import("Default__" + cls, pkg_i, pkg, cls)

        tmpl_idx = len(self.exports) + 1
        var_idx, node_idx = tmpl_idx + 1, tmpl_idx + 2

        tmpl = make_export("NormalExport", var + "_GEN_VARIABLE", self.class_idx, cls_i, cdo_i,
                           "RF_Public, RF_Transactional, RF_ArchetypeObject",
                           data=[prop("IntPropertyData", "Level", level)],
                           sbs=[self.class_idx], sbc=[cls_i, cdo_i], cbc=[self.class_idx])

        variable = make_export("PropertyExport", var, self.class_idx, objprop_cls, objprop_def,
                               "RF_Public", cbs=[cls_i], cbc=[self.class_idx])
        variable["Property"] = {
            "$type": "UAssetAPI.FieldTypes.UObjectProperty, UAssetAPI",
            "PropertyClass": cls_i, "ArrayDim": "TArray", "ElementSize": 0,
            "PropertyFlags": "CPF_BlueprintVisible, CPF_InstancedReference, CPF_NonTransactional",
            "RepNotifyFunc": "None", "BlueprintReplicationCondition": "COND_None",
            "RawValue": None, "Next": None}

        used = {e["ObjectName"] for e in self.exports}
        k = 0
        while f"SCS_Node_{k}" in used:
            k += 1
        node = make_export(
            "NormalExport", f"SCS_Node_{k}", self.scs_idx, scsnode_cls, scsnode_def,
            "RF_Transactional",
            data=[prop("ObjectPropertyData", "ComponentClass", cls_i),
                  prop("ObjectPropertyData", "ComponentTemplate", tmpl_idx),
                  guid_struct("VariableGuid", "{" + str(uuid.uuid4()).upper() + "}"),
                  prop("NamePropertyData", "InternalVariableName", var)],
            cbs=[tmpl_idx, cls_i], sbc=[scsnode_cls, scsnode_def], cbc=[self.scs_idx])

        self.exports += [tmpl, variable, node]

        self.class_exp["Children"].append(var_idx)
        self.class_exp["SerializationBeforeSerializationDependencies"].append(var_idx)
        for d in self.scs_exp["Data"]:
            if d["Name"] in ("RootNodes", "AllNodes"):
                d["Value"].append(prop("ObjectPropertyData", str(len(d["Value"])), node_idx))
        self.scs_exp["CreateBeforeSerializationDependencies"].append(node_idx)
        print(f"  {var} ajoute (Level {level}) : template={tmpl_idx} variable={var_idx} noeud={node_idx}")
        print(f"    package : {pkg}")

        self._update_names(n_imports0, n_exports0)

    # ---------------------------------------------------------- suppression
    def remove_enchant(self, spec):
        pkg, cls, var = parse_remove(spec, self.db)

        existing = [n for n in self.scs_nodes() if n[1] == var]
        if not existing:
            print(f"  {var} absent -> rien a supprimer")
            return

        node_idx, _, tmpl_idx, _ = existing[0]
        var_idx = next((i + 1 for i, e in enumerate(self.exports)
                        if e["ObjectName"] == var and e["$type"].endswith("PropertyExport, UAssetAPI")), None)

        # Retirer le noeud des listes SCS
        for d in self.scs_exp["Data"]:
            if d["Name"] in ("RootNodes", "AllNodes"):
                d["Value"] = [it for it in d["Value"] if it["Value"] != node_idx]
                for i, it in enumerate(d["Value"]):
                    it["Name"] = str(i)
        self.scs_exp["CreateBeforeSerializationDependencies"] = [
            v for v in self.scs_exp["CreateBeforeSerializationDependencies"] if v != node_idx]

        # Retirer la variable de la classe
        self.class_exp["Children"] = [v for v in self.class_exp["Children"] if v != var_idx]
        self.class_exp["SerializationBeforeSerializationDependencies"] = [
            v for v in self.class_exp["SerializationBeforeSerializationDependencies"] if v != var_idx]

        # Supprimer les exports (noeud, template, variable) puis reindexer
        to_remove = {node_idx, tmpl_idx}
        if var_idx:
            to_remove.add(var_idx)
        self._remove_exports(to_remove)
        print(f"  {var} supprime (noeud={node_idx}, template={tmpl_idx}" +
              (f", variable={var_idx}" if var_idx else "") + ")")

    def _remove_exports(self, to_remove):
        """Supprime les exports donnes et reindexe toutes les references."""
        E = self.exports
        # ancienne index (1-based) -> nouvelle index (1-based), 0 si supprime
        mapping = {}
        new_exports = []
        for old_i, e in enumerate(E, 1):
            if old_i in to_remove:
                mapping[old_i] = 0
            else:
                mapping[old_i] = len(new_exports) + 1
                new_exports.append(e)

        def map_ref(v):
            if v > 0:
                if v not in mapping:
                    die(f"reference vers export {v} introuvable")
                return mapping[v]
            return v  # imports (negatifs) inchanges

        def clean_list(lst):
            return [map_ref(v) for v in lst if not (v > 0 and mapping.get(v) == 0)]

        def walk(obj):
            if isinstance(obj, dict):
                t = obj.get("$type", "")
                for k in list(obj.keys()):
                    if k in ("OuterIndex", "ClassIndex", "SuperIndex", "TemplateIndex", "PropertyClass"):
                        v = obj[k]
                        if isinstance(v, int):
                            if v > 0 and mapping.get(v) == 0:
                                obj[k] = 0
                            else:
                                obj[k] = map_ref(v)
                    elif k in DEP_KEYS or k == "Children":
                        if isinstance(obj[k], list):
                            obj[k] = clean_list(obj[k])
                    elif k == "Value" and t.endswith("ObjectPropertyData, UAssetAPI"):
                        v = obj[k]
                        if isinstance(v, int) and v > 0:
                            obj[k] = map_ref(v) if mapping.get(v) != 0 else 0
                    else:
                        walk(obj[k])
            elif isinstance(obj, list):
                for x in obj:
                    walk(x)

        self.exports = new_exports
        self.a["Exports"] = new_exports
        walk(self.a)

        # Mettre a jour les indices memorises
        self.class_idx = mapping.get(self.class_idx, self.class_idx)
        self.scs_idx = mapping.get(self.scs_idx, self.scs_idx)
        self.class_exp = self.exports[self.class_idx - 1]
        self.scs_exp = self.exports[self.scs_idx - 1]

        while len(self.a["DependsMap"]) < len(self.exports):
            self.a["DependsMap"].append([])
        self.a["DependsMap"] = self.a["DependsMap"][:len(self.exports)]
        self.a["Generations"][0]["ExportCount"] = len(self.exports)

    # ---------------------------------------------------------- names
    def _update_names(self, n_imports0, n_exports0):
        needed = set()
        for e in self.exports[n_exports0:]:
            names_used(e, needed)
            needed.add(re.sub(r"_\d+$", "", e["ObjectName"]) if e["ObjectName"].startswith("SCS_Node_")
                       else e["ObjectName"])
        for im in self.imports[n_imports0:]:
            needed.update((im["ObjectName"], im["ClassPackage"], im["ClassName"]))
        needed.update(("Level", "IntProperty", "ObjectProperty", "SCS_Node"))
        for nm in sorted(needed):
            if nm and not nm.isdigit() and nm not in self.a["NameMap"]:
                self.a["NameMap"].append(nm)
                print(f"  nom ajoute au NameMap : {nm}")

        while len(self.a["DependsMap"]) < len(self.exports):
            self.a["DependsMap"].append([])
        self.a["Generations"][0]["ExportCount"] = len(self.exports)
        self.a["Generations"][0]["NameCount"] = len(self.a["NameMap"])
        self.a["NamesReferencedFromExportDataCount"] = len(self.a["NameMap"])

    def save(self, dst):
        validate(self.a)
        with open(dst, "w", encoding="utf-8") as f:
            json.dump(self.a, f, indent=2, ensure_ascii=False)
        print(f"OK -> {dst}")


def collect_inputs(inputs):
    """Accepte des fichiers JSON et/ou des dossiers.

    Retourne une liste de (chemin source, chemin relatif a la racine d'entree),
    ce qui permet de preserver l'arborescence dans le dossier de sortie.
    """
    files = []
    for item in inputs:
        if os.path.isdir(item):
            base = os.path.normpath(item)
            for root, _, names in os.walk(base):
                for n in sorted(names):
                    if n.endswith(".json"):
                        path = os.path.join(root, n)
                        files.append((path, os.path.relpath(path, base)))
        elif os.path.isfile(item):
            files.append((item, os.path.basename(item)))
        else:
            die(f"entree introuvable : {item}")
    return files


def main():
    p = argparse.ArgumentParser(description="Ajoute/supprime des enchantements sur des mobs Minecraft Dungeons (JSON UAssetAPI).",
                                formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    p.add_argument("inputs", nargs="*", help="JSON du/des mob(s) ou dossier(s) les contenant")
    p.add_argument("-e", "--enchant", action="append", default=[], metavar="NOM[:NIVEAU]",
                   help="enchantement a ajouter (repetable)")
    p.add_argument("-x", "--remove", action="append", default=[], metavar="NOM",
                   help="enchantement a supprimer (repetable)")
    p.add_argument("-o", "--output", help="fichier de sortie (1 entree) ou dossier (plusieurs)")
    p.add_argument("--info", action="store_true", help="liste les composants SCS des mobs et quitte")
    p.add_argument("--enchantments-file", default=DEFAULT_DB, metavar="FICHIER",
                   help=f"base des enchantements valides (defaut : {DEFAULT_DB})")
    p.add_argument("--list-enchantments", action="store_true",
                   help="liste les enchantements valides (nom court et package) et quitte")
    p.add_argument("--mob-list", default=DEFAULT_MOB_LIST, metavar="FICHIER",
                   help=f"liste des blueprints de mobs modifiables (defaut : {DEFAULT_MOB_LIST})")
    p.add_argument("--strict", action="store_true",
                   help="erreur au lieu d'ignorer les blueprints hors de la liste des mobs")
    args = p.parse_args()

    db = load_enchantment_db(args.enchantments_file)
    mobs = load_mob_list(args.mob_list)

    if args.list_enchantments:
        for d in sorted(db, key=lambda x: (db[x], x)):
            print(f"{db[d]:<35} {d}/BP_{db[d]}")
        print(f"\n{len(db)} dossiers d'enchantements. "
              "Un nom court ambigu doit etre remplace par le chemin complet du package.")
        return

    if not args.inputs:
        p.error("indiquez au moins un fichier JSON ou dossier en entree")
    if not args.info and not args.enchant and not args.remove:
        p.error("indiquez au moins un enchantement avec -e ou -x (ou utilisez --info)")

    files = collect_inputs(args.inputs)
    if not files:
        die("aucun fichier JSON trouve")

    # -o designe un dossier de sortie (arborescence preservee) sauf si une
    # seule entree est fournie et que -o designe un fichier .json.
    out_is_dir = bool(args.output) and (
        len(files) > 1 or os.path.isdir(args.output)
        or args.output.endswith("/") or args.output.endswith(os.sep))
    if out_is_dir:
        os.makedirs(args.output, exist_ok=True)

    modified = skipped = 0
    for src, rel in files:
        if not args.output:
            root = os.path.splitext(os.path.basename(src))[0]
            dst = os.path.join(os.path.dirname(src) or ".", f"{root}_enchanted.json")
        elif not out_is_dir:
            dst = args.output
        else:
            rel_root, rel_ext = os.path.splitext(rel)
            dst = os.path.join(args.output, f"{rel_root}_enchanted{rel_ext}")
            os.makedirs(os.path.dirname(dst), exist_ok=True)

        if not args.info:
            print(f"== {src}")
            name = blueprint_name(src)
            if name not in mobs:
                if args.strict:
                    die(f"'{name}' ne figure pas dans la liste des mobs autorises ({args.mob_list})")
                print(f"  IGNORE : '{name}' n'est pas un blueprint de mob autorise")
                skipped += 1
                continue
        editor = MobEditor(src, db)
        if args.info:
            editor.info()
            continue
        for spec in args.remove:
            editor.remove_enchant(spec)
        for spec in args.enchant:
            editor.add_enchant(spec)
        editor.save(dst)
        modified += 1

    if not args.info:
        print(f"\nTermine : {modified} fichier(s) modifie(s), {skipped} ignore(s).")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Supprime le drop d'items a la mort des mobs de Minecraft Dungeons.

Travaille sur le JSON exporte par UAssetAPI / UAssetGUI (UE 4.22) d'un
Blueprint de mob (BP_xxxCharacter). Deux mecanismes de drop sont traites :

  - Les composants de drop AJOUTES par le blueprint via son SCS
    (SimpleConstructionScript), par exemple le noeud « LootTableItemDrop »
    (classe LootTableItemDropComponent) : le noeud SCS, son template et sa
    variable sont supprimes, avec reindexation complete des exports.
  - Les composants de drop HERITES du Blueprint parent (GearDrop,
    RollingDrop, ...) : on ne peut pas les supprimer sans toucher au parent,
    on neutralise donc leurs proprietés : LootTable vidée, bEnableDrops=False,
    IncludeUniques=False, RarityChanceCategory=Unset (uniquement les
    propriétés presentes dans le template).

Un template référence aussi par les Records d'héritage n'est JAMAIS
supprimé : il est neutralisé à la place.

Exemples
--------
  # un fichier
  python remove_item_drops.py BP_MooShroomAncientCharacter.json

  # plusieurs fichiers d'un coup (-o = dossier de sortie)
  python remove_item_drops.py BP_A.json BP_B.json -o sortie/

  # tout un dossier de JSON, arborescence preservée dans -o
  python remove_item_drops.py ./json_mobs/ -o sortie/

  # ne neutraliser que les propriétés, sans supprimer les noeuds SCS
  python remove_item_drops.py mob.json --properties-only

  # lister les composants de drop détectés et quitter
  python remove_item_drops.py BP_MooShroomAncientCharacter.json --info

Sortie
------
Sans -o, le fichier modifié est écrit à côté de l'original avec le suffixe
_no_drops.json. Si -o désigne un dossier, l'arborescence relative à chaque
dossier d'entrée est préservée. Si aucun composant de drop n'est détecté,
aucun fichier de sortie n'est créé.
"""
import argparse
import json
import os
import sys

DROP_COMPONENT_CLASSES = {
    "LootTableItemDropComponent",
    "PredefinedItemDropComponent",
    "RollingDropComponent",
}
DEP_KEYS = ("SerializationBeforeSerializationDependencies",
            "CreateBeforeSerializationDependencies",
            "SerializationBeforeCreateDependencies",
            "CreateBeforeCreateDependencies")
OBJ = "UAssetAPI.PropertyTypes.Objects."
UNSET_RARITY = "EItemRarityChanceCategory::Unset"


def die(msg):
    sys.exit(f"ERREUR : {msg}")


def prop(kind, name, value):
    return {"$type": f"{OBJ}{kind}, UAssetAPI", "Name": name, "ArrayIndex": 0,
            "PropertyGuid": None, "IsZero": False, "PropertyTagFlags": "None",
            "PropertyTypeName": None, "PropertyTagExtensions": "NoExtension",
            "Value": value}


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


class DropRemover:
    def __init__(self, src):
        self.src = src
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
        self.scs_exp = self.exports[self.scs_idx - 1] if self.scs_idx else None

    def imp_name(self, i):
        return self.imports[-i - 1]["ObjectName"] if i < 0 else self.exports[i - 1]["ObjectName"]

    def export_class_name(self, e):
        """Nom de la classe d'un export, via son ClassIndex (import ou export)."""
        ci = e.get("ClassIndex", 0)
        if ci == 0:
            return None
        if ci < 0:
            return self.imports[-ci - 1]["ObjectName"]
        return self.exports[ci - 1].get("ObjectName")

    def scs_nodes(self):
        """[(index export noeud, nom variable, index template, index classe)]."""
        res = []
        if self.scs_exp is None:
            return res
        for d in self.scs_exp["Data"]:
            if d["Name"] == "AllNodes":
                for it in d["Value"]:
                    n = self.exports[it["Value"] - 1]
                    dd = {x["Name"]: x for x in n["Data"]}
                    res.append((it["Value"], dd["InternalVariableName"]["Value"],
                                dd["ComponentTemplate"]["Value"], dd["ComponentClass"]["Value"]))
        return res

    def is_drop_class(self, class_name):
        return class_name in DROP_COMPONENT_CLASSES

    def drop_scs_nodes(self):
        """Noeuds SCS dont la classe est un composant de drop."""
        out = []
        for node_idx, var, tmpl_idx, cls_idx in self.scs_nodes():
            cls_name = self.imp_name(cls_idx) if cls_idx < 0 else self.exports[cls_idx - 1].get("ObjectName")
            if self.is_drop_class(cls_name):
                out.append((node_idx, var, tmpl_idx, cls_idx, cls_name))
        return out

    def drop_templates(self):
        """Exports (templates) dont la classe est un composant de drop."""
        out = []
        for i, e in enumerate(self.exports, 1):
            if e["$type"].endswith("NormalExport, UAssetAPI") and self.is_drop_class(self.export_class_name(e)):
                out.append((i, e["ObjectName"], self.export_class_name(e)))
        return out

    def template_referenced_by_records(self, tmpl_idx):
        """True si le template est référence par les Records d'héritage (ou ailleurs
        que dans son propre noeud SCS) : il ne faut alors pas le supprimer."""
        for i, e in enumerate(self.exports, 1):
            if e["$type"].endswith(("ClassExport, UAssetAPI", "FunctionExport, UAssetAPI")):
                continue
            for d in e.get("Data", []):
                if d.get("Name") == "ComponentTemplate" and d.get("Value") == tmpl_idx:
                    # Le noeud SCS lui-meme reference son template : autorise.
                    if e["$type"].endswith("NormalExport, UAssetAPI") and any(
                            n[0] == i for n in self.scs_nodes()):
                        continue
                    return True
        return False

    def info(self):
        print(f"== {self.src}")
        nodes = self.drop_scs_nodes()
        templates = self.drop_templates()
        if not nodes and not templates:
            print("  aucun composant de drop detecte")
            return
        for node_idx, var, tmpl_idx, cls_idx, cls_name in nodes:
            ref = self.template_referenced_by_records(tmpl_idx)
            action = "neutralisation (template référence par les Records d'héritage)" if ref else "suppression du noeud SCS"
            print(f"  SCS  {var:<28} {cls_name:<32} noeud={node_idx} template={tmpl_idx} -> {action}")
        for idx, name, cls_name in templates:
            inscs = any(t == idx for _, _, t, _, _ in nodes)
            if not inscs:
                print(f"  TEMPLATE {name:<28} {cls_name:<32} export={idx} -> neutralisation des propriétés")

    # ---------------------------------------------------------- neutralisation
    def neutralize_template(self, tmpl_idx):
        """Neutralise les propriétés de drop connues, presentes dans le template."""
        e = self.exports[tmpl_idx - 1]
        changed = []
        for d in e.get("Data", []):
            name = d.get("Name")
            if name == "LootTable" and isinstance(d.get("Value"), list) and d["Value"]:
                d["Value"] = []
                changed.append("LootTable vidée")
            elif name == "bEnableDrops" and d.get("Value") is not False:
                d["Value"] = False
                changed.append("bEnableDrops=False")
            elif name == "IncludeUniques" and d.get("Value") is not False:
                d["Value"] = False
                changed.append("IncludeUniques=False")
            elif name == "RarityChanceCategory" and d.get("Value") != UNSET_RARITY:
                d["Value"] = UNSET_RARITY
                changed.append("RarityChanceCategory=Unset")
        if not changed:
            changed.append("déjà neutralisé (aucune propriété active)")
        print(f"    template {e['ObjectName']} (export {tmpl_idx}) : " + ", ".join(changed))

    # ---------------------------------------------------------- suppression SCS
    def remove_scs_drop_nodes(self):
        """Supprime les noeuds SCS de drop sures, puis neutralise les autres.

        Passe 1 : supprime les noeuds dont le template n'est référence que par
        le noeud SCS lui-meme (reindexation apres chaque suppression).
        Passe 2 : les noeuds restants ont un template référence par les Records
        d'héritage ; on ne touche pas au SCS, on neutralise le template.
        """
        while True:
            candidate = None
            for node_idx, var, tmpl_idx, cls_idx, cls_name in self.drop_scs_nodes():
                if not self.template_referenced_by_records(tmpl_idx):
                    candidate = (node_idx, var, tmpl_idx, cls_name)
                    break
            if candidate is None:
                break
            node_idx, var, tmpl_idx, cls_name = candidate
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

            to_remove = {node_idx, tmpl_idx}
            if var_idx:
                to_remove.add(var_idx)
            self._remove_exports(to_remove)
            print(f"  {var} ({cls_name}) supprime : noeud={node_idx}, template={tmpl_idx}" +
                  (f", variable={var_idx}" if var_idx else ""))

        for node_idx, var, tmpl_idx, cls_idx, cls_name in self.drop_scs_nodes():
            print(f"  {var} ({cls_name}) : noeud SCS conserve (template référence par les Records d'héritage)")
            self.neutralize_template(tmpl_idx)

    def neutralize_remaining_templates(self, include_scs=False):
        """Neutralise les templates de drop restants.

        Par defaut, ceux reference par un noeud SCS sont exclus (traites lors
        de la suppression SCS) ; include_scs=True les neutralise aussi, ce qui
        est necessaire en mode --properties-only.
        """
        handled = set() if include_scs else {t for _, _, t, _, _ in self.drop_scs_nodes()}
        for idx, name, cls_name in self.drop_templates():
            if idx in handled:
                continue
            print(f"  template {name} ({cls_name}) export={idx}")
            self.neutralize_template(idx)

    # ---------------------------------------------------------- reindexation
    def _remove_exports(self, to_remove):
        """Supprime les exports donnes et reindexe toutes les references."""
        E = self.exports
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

        self.class_idx = mapping.get(self.class_idx, self.class_idx)
        self.scs_idx = mapping.get(self.scs_idx, self.scs_idx)
        self.class_exp = self.exports[self.class_idx - 1]
        self.scs_exp = self.exports[self.scs_idx - 1] if self.scs_idx else None

        while len(self.a["DependsMap"]) < len(self.exports):
            self.a["DependsMap"].append([])
        self.a["DependsMap"] = self.a["DependsMap"][:len(self.exports)]
        self.a["Generations"][0]["ExportCount"] = len(self.exports)

    def save(self, dst):
        validate(self.a)
        with open(dst, "w", encoding="utf-8") as f:
            json.dump(self.a, f, indent=2, ensure_ascii=False)
        print(f"OK -> {dst}")


def main():
    p = argparse.ArgumentParser(description="Supprime le drop d'items a la mort des mobs Minecraft Dungeons (JSON UAssetAPI).",
                                formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    p.add_argument("inputs", nargs="+", help="JSON du/des mob(s) ou dossier(s) les contenant")
    p.add_argument("-o", "--output", help="fichier de sortie (1 entree) ou dossier (plusieurs)")
    p.add_argument("--info", action="store_true", help="liste les composants de drop detectes et quitte")
    p.add_argument("--properties-only", action="store_true",
                   help="neutralise les propriétés sans supprimer les noeuds SCS")
    args = p.parse_args()

    files = collect_inputs(args.inputs)
    if not files:
        die("aucun fichier JSON trouve")

    out_is_dir = bool(args.output) and (
        len(files) > 1 or os.path.isdir(args.output)
        or args.output.endswith("/") or args.output.endswith(os.sep))
    if out_is_dir:
        os.makedirs(args.output, exist_ok=True)

    modified = skipped = 0
    for src, rel in files:
        if not args.output:
            root = os.path.splitext(os.path.basename(src))[0]
            dst = os.path.join(os.path.dirname(src) or ".", f"{root}_no_drops.json")
        elif not out_is_dir:
            dst = args.output
        else:
            rel_root, rel_ext = os.path.splitext(rel)
            dst = os.path.join(args.output, f"{rel_root}_no_drops{rel_ext}")
            os.makedirs(os.path.dirname(dst), exist_ok=True)

        if not args.info:
            print(f"== {src}")
        remover = DropRemover(src)
        if args.info:
            remover.info()
            continue

        if not remover.drop_scs_nodes() and not remover.drop_templates():
            print("  aucun composant de drop detecte -> ignore")
            skipped += 1
            continue

        if args.properties_only:
            remover.neutralize_remaining_templates(include_scs=True)
        else:
            remover.remove_scs_drop_nodes()
            remover.neutralize_remaining_templates()
        remover.save(dst)
        modified += 1

    if not args.info:
        print(f"\nTermine : {modified} fichier(s) modifie(s), {skipped} ignore(s).")


if __name__ == "__main__":
    main()

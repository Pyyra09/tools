using System.Text.Json;
using UAssetAPI;
using UAssetAPI.Exporter;

// ============================================================================
// UassetConverter - Convertit des fichiers .uasset en .json (format UAssetAPI)
//
// Usage :
//   UassetConverter <dossier_entree> <dossier_sortie> [version_ue]
//
// Examples :
//   UassetConverter .\\Textures ./json_output 4.22
//   UassetConverter .\\Blueprints ./json_output 4.22
//
// La version UE par defaut est 4.22 (Minecraft Dungeons).
// L'arborescence des dossiers est preservee dans la sortie.
// ============================================================================

if (args.Length < 2)
{
    Console.WriteLine("Usage : UassetConverter <dossier_entree> <dossier_sortie> [version_ue]");
    Console.WriteLine("Example : UassetConverter .\\Assets ./json_output 4.22");
    Console.WriteLine("Version UE par defaut : 4.22");
    return 1;
}

string inputDir = args[0];
string outputDir = args[1];
string ueVersion = args.Length >= 3 ? args[2] : "4.22";

if (!Directory.Exists(inputDir))
{
    Console.Error.WriteLine($"ERREUR : le dossier d'entree '{inputDir}' n'existe pas.");
    return 1;
}

Directory.CreateDirectory(outputDir);

// Options de lecture UAssetAPI pour la version UE cible
var readOptions = new AssetReadOptions
{
    Language = UAssetLanguage.Undefined,
    // Pour UE 4.22, on utilise les versions d'objects standard UE4
};

var jsonOptions = new JsonSerializerOptions
{
    WriteIndented = true,
    PropertyNamingPolicy = null,
};

int totalFiles = 0;
int successCount = 0;
int errorCount = 0;

// Parcourt recursivement tous les fichiers .uasset
var uassetFiles = Directory.GetFiles(inputDir, "*.uasset", SearchOption.AllDirectories);

Console.WriteLine($"Version UE : {ueVersion}");
Console.WriteLine($"Fichiers .uasset trouves : {uassetFiles.Length}");
Console.WriteLine($"Dossier d'entree  : {Path.GetFullPath(inputDir)}");
Console.WriteLine($"Dossier de sortie : {Path.GetFullPath(outputDir)}");
Console.WriteLine();

foreach (var file in uassetFiles)
{
    totalFiles++;
    string relativePath = Path.GetRelativePath(inputDir, file);
    string outputPath = Path.Combine(outputDir, Path.ChangeExtension(relativePath, ".json"));
    string outputSubDir = Path.GetDirectoryName(outputPath);
    if (!string.IsNullOrEmpty(outputSubDir))
        Directory.CreateDirectory(outputSubDir);

    try
    {
        Console.Write($"  [{totalFiles}/{uassetFiles.Length}] {relativePath} ... ");

        using var fs = new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.Read);
        var asset = new UAsset(UAssetLanguage.Undefined, new FileAssetArchiver(inputDir));
        asset.Read(fs, readOptions);

        string json = JsonSerializer.Serialize(asset, jsonOptions);
        File.WriteAllText(outputPath, json);

        Console.WriteLine("OK");
        successCount++;
    }
    catch (Exception ex)
    {
        Console.WriteLine($"ERREUR : {ex.Message}");
        errorCount++;
    }
}

Console.WriteLine();
Console.WriteLine($"Termine : {successCount} succes, {errorCount} erreurs, {totalFiles} total.");
return errorCount > 0 ? 1 : 0;

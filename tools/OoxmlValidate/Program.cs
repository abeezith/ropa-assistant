// CI helper: validates .xlsx files against the Office Open XML schema with Microsoft's Open XML SDK.
using DocumentFormat.OpenXml;
using DocumentFormat.OpenXml.Packaging;
using DocumentFormat.OpenXml.Validation;

int total = 0;
foreach (var path in args)
{
    using var doc = SpreadsheetDocument.Open(path, false);
    var errors = new OpenXmlValidator(FileFormatVersions.Office2019).Validate(doc).ToList();
    Console.WriteLine($"{Path.GetFileName(path)}: {errors.Count} schema error(s)");
    foreach (var e in errors.Take(40))
        Console.WriteLine($"  {e.Part?.Uri} {e.Path?.XPath} :: {e.Description}");
    total += errors.Count;
}
return total == 0 ? 0 : 1;

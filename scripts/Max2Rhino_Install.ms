/*
 * Max2Rhino_Install.ms
 * Macroscript installer for Autodesk 3ds Max 2027 (Python 3.13 + PySide6).
 * Update `repoRoot` below if you cloned MAX2RHINO to a different folder.
 */
macroScript Max2RhinoExport
    category:"Max2Rhino"
    toolTip:"Export scene or selection to editable Rhino (.3dm)"
    buttonText:"Max2Rhino"
(
    on execute do
    (
        local scriptDir = getFilenamePath (getSourceFileName())
        local repoRoot = pathConfig.removePathLeaf (trimRight scriptDir "\\/")
        local entryScript = pathConfig.appendPath repoRoot @"max2rhino\max_entry.py"
        if doesFileExist entryScript then
        (
            python.ExecuteFile entryScript
        )
        else
        (
            messageBox ("Max2Rhino entrypoint not found:\n" + entryScript + "\nEdit Max2Rhino_Install.ms with your repository path.") title:"Max2Rhino"
        )
    )
)

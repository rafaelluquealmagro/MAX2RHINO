/*
 * Max2Rhino.mcr
 * MacroScripts packaged inside Max2Rhino.bundle/Contents/macroscripts/.
 * Provides:
 *   - Max2RhinoExport : Opens the Max2Rhino exporter dialog (non-destructive).
 *   - Max2RhinoReload : Hot-reloads max2rhino Python modules without restarting 3ds Max 2027
 *                       when technically safe, and reports explicitly when a restart is required.
 */
macroScript Max2RhinoExport
    category:"Max2Rhino"
    toolTip:"Export scene or selection to editable Rhino (.3dm)"
    buttonText:"Export to Rhino"
(
    on execute do
    (
        local scriptDir = getFilenamePath (getSourceFileName())
        local pyFile = pathConfig.appendPath scriptDir @"..\python\launch_entry.py"
        if doesFileExist pyFile then
        (
            python.ExecuteFile pyFile
        )
        else
        (
            messageBox ("Max2Rhino launcher not found:\n" + pyFile) title:"Max2Rhino"
        )
    )
)

macroScript Max2RhinoReload
    category:"Max2Rhino"
    toolTip:"Reload Max2Rhino Python modules (reports if 3ds Max restart is required)"
    buttonText:"Reload Max2Rhino"
(
    on execute do
    (
        local scriptDir = getFilenamePath (getSourceFileName())
        local pyFile = pathConfig.appendPath scriptDir @"..\python\reload_entry.py"
        if doesFileExist pyFile then
        (
            python.ExecuteFile pyFile
        )
        else
        (
            messageBox ("Max2Rhino reload script not found:\n" + pyFile) title:"Max2Rhino"
        )
    )
)

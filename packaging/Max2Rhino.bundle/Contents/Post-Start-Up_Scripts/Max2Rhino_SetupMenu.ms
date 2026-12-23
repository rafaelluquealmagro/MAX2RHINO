/*
 * Max2Rhino_SetupMenu.ms
 * Registers Max2Rhino menu entries in 3ds Max 2027 using the modern #cuiRegisterMenus callback.
 * Does not modify any existing scene or other plugins' menu items.
 */
(
    function max2RhinoMenuCallback =
    (
        local menuMgr = callbacks.notificationParam()
        local mainMenuBar = menuMgr.mainMenuBar

        -- Standard Help menu GUID in 3ds Max 2025+/2027
        local helpMenuId = "cee8f758-2199-411b-81e7-d3ff4a80d143"
        local max2RhinoMenuId = "7617B207-2346-46F6-9881-F38751C8D995"
        local subMenu = mainMenuBar.CreateSubMenu max2RhinoMenuId "Max2Rhino" beforeId:helpMenuId

        -- 647394: MacroScript Action Table ID
        local macroTableId = 647394
        subMenu.CreateAction "E05B9136-3778-4850-B31B-FD7D2A7EF0AD" macroTableId "Max2RhinoExport`Max2Rhino"
        subMenu.CreateSeparator "3C7F7D49-CAFB-40C8-B4DA-BD6DA29ED7D8"
        subMenu.CreateAction "22EA96DF-533E-426D-A0F7-C6BAB756EF3B" macroTableId "Max2RhinoReload`Max2Rhino"
    )

    callbacks.removeScripts id:#max2RhinoMenu
    callbacks.addScript #cuiRegisterMenus max2RhinoMenuCallback id:#max2RhinoMenu
)

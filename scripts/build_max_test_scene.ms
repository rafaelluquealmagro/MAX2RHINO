/*
 * build_max_test_scene.ms
 * Generates the 100% synthetic Max2Rhino 1,000 mm verification scene directly inside 3ds Max 2027:
 *   - 1,000 x 1,000 x 1,000 mm Editable_Poly cube (6 quads) with VRayMtl glass (or PhysicalMaterial fallback)
 *   - 2 instanced Editable_Poly panels (Panel_Repeated_A / Panel_Repeated_B) sharing 1 base object
 *   - Synthetic bitmap texture generated in %TEMP%\max2rhino_test_assets\albedo.png (no external assets)
 *   - Nested layers: Architecture -> Glazing, Panels
 *   - Group: RepeatedPanels
 *   - Target camera: Cam_Synthetic_Main (35 mm)
 *
 * Safe: asks confirmation if the current scene already has objects.
 */
(
    local proceed = true
    if objects.count > 0 do (
        proceed = queryBox "La escena actual contiene objetos.\n¿Desea añadir los objetos sintéticos de prueba Max2Rhino igualmente?" title:"Max2Rhino — Escena sintética"
    )

    if proceed then (
        local tempDir = (getDir #temp) + @"\max2rhino_test_assets"
        makeDir tempDir all:true
        local texPath = tempDir + @"\albedo.png"

        -- Generate a 256x256 synthetic checker bitmap using .NET (zero commercial assets)
        local bmp = dotNetObject "System.Drawing.Bitmap" 256 256
        local g = (dotNetClass "System.Drawing.Graphics").FromImage bmp
        local c1 = (dotNetClass "System.Drawing.Color").FromArgb 180 145 110
        local c2 = (dotNetClass "System.Drawing.Color").FromArgb 120 88 60
        local b1 = dotNetObject "System.Drawing.SolidBrush" c1
        local b2 = dotNetObject "System.Drawing.SolidBrush" c2
        g.FillRectangle b1 0 0 256 256
        for iy = 0 to 7 do (
            for ix = 0 to 7 do (
                if (mod (ix + iy) 2) == 0 do (
                    g.FillRectangle b2 (ix * 32) (iy * 32) 32 32
                )
            )
        )
        g.Dispose()
        b1.Dispose()
        b2.Dispose()
        bmp.Save texPath (dotNetClass "System.Drawing.Imaging.ImageFormat").Png
        bmp.Dispose()

        -- Layers (nested hierarchy)
        fn getOrCreateLayer layerName = (
            local lyr = LayerManager.getLayerFromName layerName
            if lyr == undefined do lyr = LayerManager.newLayerFromName layerName
            lyr
        )
        local lyrArch = getOrCreateLayer "Architecture"
        local lyrGlazing = getOrCreateLayer "Glazing"
        local lyrPanels = getOrCreateLayer "Panels"
        lyrGlazing.setParent lyrArch
        lyrPanels.setParent lyrArch

        -- Materials (prefer VRayMtl when V-Ray 7 is installed)
        local hasVRay = (VRayMtl != undefined)
        local matGlass = undefined
        local matWood = undefined

        local bmpTex = Bitmaptexture filename:texPath name:"Synthetic_Albedo"
        bmpTex.coords.U_Tiling = 2.0
        bmpTex.coords.V_Tiling = 2.0

        if hasVRay then (
            matGlass = VRayMtl name:"VRay_ClearGlass"
            matGlass.Diffuse = color 242 252 255
            matGlass.Reflection = color 230 230 230
            matGlass.reflection_glossiness = 0.98
            matGlass.Refraction = color 242 250 255
            matGlass.refraction_glossiness = 0.99
            matGlass.refraction_ior = 1.52

            matWood = VRayMtl name:"VRay_WoodBitmap"
            matWood.Diffuse = color 180 145 110
            matWood.Reflection = color 64 64 64
            matWood.reflection_glossiness = 0.72
            matWood.texmap_diffuse = bmpTex
        ) else (
            format "[Max2Rhino] VRayMtl no detectado; usando PhysicalMaterial como respaldo.\n"
            matGlass = PhysicalMaterial name:"VRay_ClearGlass"
            matGlass.base_color = color 242 252 255
            matGlass.transparency = 0.92
            matGlass.trans_ior = 1.52
            matGlass.roughness = 0.02

            matWood = PhysicalMaterial name:"VRay_WoodBitmap"
            matWood.base_color_map = bmpTex
            matWood.roughness = 0.28
        )

        -- Glass cube 1,000 mm (Editable_Poly = 6 native quads)
        local glassCube = Box name:"GlassCube_1000mm" width:1000 length:1000 height:1000 pos:[0, 0, 0] mapcoords:true
        convertToPoly glassCube
        glassCube.material = matGlass
        lyrGlazing.addNode glassCube

        -- Two repeated/instanced panels sharing 1 base Editable_Poly
        local panelA = Box name:"Panel_Repeated_A" width:1000 length:200 height:1000 pos:[1500, 0, 0] mapcoords:true
        convertToPoly panelA
        panelA.material = matWood
        lyrPanels.addNode panelA

        local panelB = instance panelA name:"Panel_Repeated_B"
        panelB.pos = [3000, 500, 0]
        rotate panelB (angleaxis 45 [0, 0, 1])
        lyrPanels.addNode panelB

        group #(panelA, panelB) name:"RepeatedPanels"

        -- Target camera (35 mm)
        local cam = Targetcamera name:"Cam_Synthetic_Main" pos:[5000, -4500, 2800] target:(Targetobject pos:[1500, 250, 500])
        cam.fov = 54.43 -- ~35 mm horizontal FOV on 36 mm full-frame sensor
        lyrArch.addNode cam

        max zoomext all
        format "[Max2Rhino] Escena sintetica creada. Textura en: %\n" texPath
        format "[Max2Rhino] Unidades actuales de sistema: % (use mm para prueba 1.000 mm).\n" units.SystemType
    )
)

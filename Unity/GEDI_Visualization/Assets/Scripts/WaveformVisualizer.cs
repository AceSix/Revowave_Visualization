using UnityEngine;
using UnityEngine.UI; // Required for UI elements

using System;
using System.IO;
using System.Collections.Generic;

using GEDIGlobals;


public partial class WaveformVisualizer : MonoBehaviour
{
    [Header("Data and Material")]
    public DataManager dataManager;
    public TerrainManager terrainManager;
    public Material waveformMaterial; // Material for waveform cylinders

    [Header("Controller")]
    public Button toggleDataScale;
    private int gediVizState = 0; // 0 = footprints, 1 = clusters, 2 = sub-clusters
    private const int VIZ_NUM_STATES = 3; // Total number of states

    [Header("Filtering Options")]
    public float waveformHeightThreshold = 5f; // Minimum height in meters for waveforms
    public float waveformEnergyThreshold = 5f; // Only render parts of the waveform above this energy

    [Header("Tiling")]
    [Tooltip("Spindles are merged into one mesh per square tile. Tile edge = this fraction of the level's render radius.")]
    [Range(0.1f, 2f)]
    public float tileSizeFraction = 0.5f;
    [Tooltip("Off = baseline for FPS comparison: one mesh, GameObject and draw call per spindle, " +
             "culled by its own distance to the camera. Read once at startup.")]
    public bool useTiles = true;

    private AppConfig appConfig;

    /// <summary>
    /// One aggregation level (footprints, clusters or sub-clusters), drawn as a set
    /// of tile meshes. Each tile is one GameObject and one draw call.
    /// </summary>
    private class SpindleLevel
    {
        public string name;               // e.g. "grid_cluster"; used for object names
        public int spindleCount;
        public string tag;
        public float spindleScale;        // localScale the spindles used to get
        public float radiusSqMultiplier;  // the level's render radius² relative to footprints
        public float renderRadius;        // in Unity units, set when tiles are built
        public Transform root;
        public readonly List<Renderer> tiles = new List<Renderer>();
        public readonly List<Rect> tileRects = new List<Rect>(); // XZ extent of each tile
    }

    [Header("Aggregation comparison")]
    [Tooltip("Dropdown that picks the aggregation strategy (GMM / Grid). Left empty, one is created under the scale button.")]
    public Dropdown aggregationDropdown;
    [Tooltip("Button that saves the current view once per aggregation strategy, from the same camera. Left empty, one is created.")]
    public Button captureButton;
    [Tooltip("Dropdown that turns the spindle texture on or off. Left empty, one is created.")]
    public Dropdown textureDropdown;
    [Tooltip("Button that saves the current view with texture on and off. Left empty, one is created.")]
    public Button captureTextureButton;
    private bool textureOn = true;
    private GameObject developerPanel;
    private Text developerMenuLabel;
    [Range(1, 4)] public int captureSuperSize = 2;
    public bool hideUIDuringCapture = true;

    // strategies[aggregationIndex][gediVizState]: 0 = footprints, 1 = clusters, 2 = sub-clusters
    private SpindleLevel[][] strategies;
    private string[] strategyNames;
    private int aggregationIndex = 0;
    private List<SpindleLevel> allLevels;
    private bool capturing = false;

    private static readonly string[] LevelNames = { "footprints", "clusters", "subclusters" };

    // ---- Read-only state for the performance logger ----
    public float DataLoadSeconds { get; private set; }
    public float MeshBuildSeconds { get; private set; }
    public float TerrainSeconds { get; private set; }
    /// <summary>Spindle renderers (tiles, or single spindles with tiling off) enabled by the last culling pass.</summary>
    public int ActiveRenderers { get; private set; }
    public bool IsReady => strategies != null;
    public bool IsCapturing => capturing;
    public bool UsesTiles => useTiles;
    public bool TextureOn => textureOn;
    public int LevelCount => VIZ_NUM_STATES;
    public int StrategyCount => strategies == null ? 0 : strategies.Length;
    public int CurrentLevel => gediVizState;
    public int CurrentAggregation => aggregationIndex;
    public static string GetLevelName(int level) => LevelNames[level];
    public string GetStrategyName(int index) => strategyNames[index];
    public int GetSpindleCount(int aggregation, int level) => strategies[aggregation][level].spindleCount;
    public int GetRendererCount(int aggregation, int level) => strategies[aggregation][level].tiles.Count;
    private PerformanceLogger performanceLogger;

    void Start()
    {
        ScalableBufferManager.ResizeBuffers(0.75f, 0.75f);

        try
        {
            appConfig = LoadConfigFromChosenFolder();

            Params.SCALE = appConfig.SCALE;
            Params.TerrainScale = appConfig.TerrainScale;
            Params.RadiusScale = appConfig.RadiusScale;
            Params.RevolutionResolution = appConfig.RevolutionResolution;
            Params.maxRenderDistance = appConfig.maxRenderDistance;

            System.Diagnostics.Stopwatch sw = System.Diagnostics.Stopwatch.StartNew();
            dataManager.LoadData(appConfig);
            DataLoadSeconds = (float)sw.Elapsed.TotalSeconds;

            sw.Restart();
            VisualizeData(this.dataManager.GetFootprints(),
                          this.dataManager.GetSubclusters(),
                          this.dataManager.GetClusters());
            MeshBuildSeconds = (float)sw.Elapsed.TotalSeconds;

            sw.Restart();
            terrainManager.LoadTexture(appConfig.terrain_texture);
            terrainManager.LoadTandemX(appConfig.dem_file);
            terrainManager.CreateTerrainTandemX();
            terrainManager.CreateTerrainMeshDELNET(this.dataManager.GetFootprints());
            TerrainSeconds = (float)sw.Elapsed.TotalSeconds;

            Camera mainCamera = Camera.main;
            if (mainCamera != null)
            {
                mainCamera.clearFlags = CameraClearFlags.SolidColor;
                mainCamera.backgroundColor = Color.black;
            }
        }
        catch (Exception e)
        {
            Debug.LogError("Startup failed: " + e.Message);
        }
    }

    public AppConfig GetConfig()
    {
        return appConfig;
    }


    public void VisualizeData(List<Footprint> footprints, List<Footprint> subclusters, List<Footprint> clusters)
    {
        // Work on a copy of the material so runtime switches (texture on/off)
        // never modify the material asset in the project.
        if (waveformMaterial != null)
        {
            waveformMaterial = new Material(waveformMaterial);
            waveformMaterial.SetFloat("_UseNoise", textureOn ? 1f : 0f);
        }

        // Render radius multipliers (on the squared radius) are the ones the
        // per-object culling used before: clusters x100, sub-clusters x10.
        // Both strategies share the footprint level; only the aggregate levels differ.
        SpindleLevel footprintLevel  = new SpindleLevel { name = "footprint",       tag = "footprint",  spindleScale = 1f,  radiusSqMultiplier = 1f };
        SpindleLevel clusterLevel    = new SpindleLevel { name = "gmm_cluster",     tag = "cluster",    spindleScale = 30f, radiusSqMultiplier = 100f };
        SpindleLevel subclusterLevel = new SpindleLevel { name = "gmm_subcluster",  tag = "subcluster", spindleScale = 10f, radiusSqMultiplier = 10f };

        float t0 = Time.realtimeSinceStartup;
        BuildTiles(footprintLevel, footprints);
        BuildTiles(subclusterLevel, subclusters);
        BuildTiles(clusterLevel, clusters);

        List<SpindleLevel[]> strategyList = new List<SpindleLevel[]> { new SpindleLevel[] { footprintLevel, clusterLevel, subclusterLevel } };
        List<string> nameList = new List<string> { "GMM" };
        allLevels = new List<SpindleLevel> { footprintLevel, clusterLevel, subclusterLevel };

        if (dataManager != null && dataManager.HasGridAggregates())
        {
            SpindleLevel gridClusterLevel    = new SpindleLevel { name = "grid_cluster",    tag = "cluster",    spindleScale = 30f, radiusSqMultiplier = 100f };
            SpindleLevel gridSubclusterLevel = new SpindleLevel { name = "grid_subcluster", tag = "subcluster", spindleScale = 10f, radiusSqMultiplier = 10f };
            BuildTiles(gridSubclusterLevel, dataManager.GetGridSubclusters());
            BuildTiles(gridClusterLevel, dataManager.GetGridClusters());
            strategyList.Add(new SpindleLevel[] { footprintLevel, gridClusterLevel, gridSubclusterLevel });
            nameList.Add("Grid");
            allLevels.Add(gridClusterLevel);
            allLevels.Add(gridSubclusterLevel);
        }

        strategies = strategyList.ToArray();
        strategyNames = nameList.ToArray();

        string summary = "";
        foreach (SpindleLevel level in allLevels)
            summary += $"{level.name} {level.spindleCount} -> {level.tiles.Count} tiles; ";
        Debug.Log($"Spindle {(useTiles ? "tiles" : "objects (tiling OFF)")} built in {Time.realtimeSinceStartup - t0:F1}s: {summary}" +
                  $"aggregation strategies: {string.Join(", ", strategyNames)}");

        if (toggleDataScale != null)
            toggleDataScale.onClick.AddListener(ChangeDataScale);
        CreateComparisonControls();
    }

    /// <summary>
    /// Builds the developer menu: a "Developer" button in the top-right corner that
    /// shows or hides a panel with the aggregation and texture dropdowns and the two
    /// capture buttons. Controls assigned in the Inspector are used where they are;
    /// missing ones are created inside the panel, copying the scale button's look,
    /// so the scene file needs no edits. The panel starts hidden.
    /// </summary>
    private void CreateComparisonControls()
    {
        RectTransform anchor = toggleDataScale != null ? toggleDataScale.GetComponent<RectTransform>() : null;
        Canvas canvas = toggleDataScale != null ? toggleDataScale.GetComponentInParent<Canvas>() : null;
        if (canvas == null)
            canvas = FindFirstObjectByType<Canvas>();
        if (canvas == null && (aggregationDropdown == null || captureButton == null ||
                               textureDropdown == null || captureTextureButton == null))
        {
            Debug.LogWarning("No canvas found for the developer menu; assign its controls in the Inspector.");
            return;
        }

        DefaultControls.Resources resources = new DefaultControls.Resources();
        Image anchorImage = toggleDataScale != null ? toggleDataScale.GetComponent<Image>() : null;
        if (anchorImage != null)
        {
            resources.standard = anchorImage.sprite;
            resources.background = anchorImage.sprite;
            resources.inputField = anchorImage.sprite;
        }
        Text anchorText = toggleDataScale != null ? toggleDataScale.GetComponentInChildren<Text>() : null;
        Vector2 controlSize = anchor != null ? anchor.rect.size : new Vector2(210f, 30f);

        // Menu root, top-right corner of the canvas (the existing controls are bottom-right).
        Transform panel = null;
        if (canvas != null)
        {
            GameObject menu = new GameObject("DeveloperMenu", typeof(RectTransform));
            RectTransform menuRt = menu.GetComponent<RectTransform>();
            menuRt.SetParent(canvas.transform, false);
            menuRt.anchorMin = menuRt.anchorMax = menuRt.pivot = new Vector2(1f, 1f);
            menuRt.anchoredPosition = new Vector2(-15f, -15f);
            menuRt.sizeDelta = controlSize;

            GameObject toggle = DefaultControls.CreateButton(resources);
            toggle.name = "DeveloperMenuButton";
            RectTransform toggleRt = toggle.GetComponent<RectTransform>();
            toggleRt.SetParent(menuRt, false);
            toggleRt.anchorMin = toggleRt.anchorMax = toggleRt.pivot = new Vector2(1f, 1f);
            toggleRt.anchoredPosition = Vector2.zero;
            toggleRt.sizeDelta = controlSize;
            CopyTextStyle(toggle, anchorText);
            developerMenuLabel = toggle.GetComponentInChildren<Text>();

            GameObject panelGo = new GameObject("DeveloperPanel", typeof(RectTransform), typeof(Image),
                                                typeof(VerticalLayoutGroup), typeof(ContentSizeFitter));
            RectTransform panelRt = panelGo.GetComponent<RectTransform>();
            panelRt.SetParent(menuRt, false);
            panelRt.anchorMin = panelRt.anchorMax = panelRt.pivot = new Vector2(1f, 1f);
            panelRt.anchoredPosition = new Vector2(0f, -(controlSize.y + 6f));
            panelGo.GetComponent<Image>().color = new Color(0f, 0f, 0f, 0.45f);
            VerticalLayoutGroup layout = panelGo.GetComponent<VerticalLayoutGroup>();
            layout.padding = new RectOffset(6, 6, 6, 6);
            layout.spacing = 6f;
            layout.childControlWidth = layout.childControlHeight = true;
            layout.childForceExpandWidth = layout.childForceExpandHeight = false;
            ContentSizeFitter fitter = panelGo.GetComponent<ContentSizeFitter>();
            fitter.horizontalFit = fitter.verticalFit = ContentSizeFitter.FitMode.PreferredSize;
            developerPanel = panelGo;
            panel = panelRt;

            toggle.GetComponent<Button>().onClick.AddListener(() => SetDeveloperMenu(!developerPanel.activeSelf));
        }

        if (aggregationDropdown == null && strategies.Length > 1 && panel != null)
            aggregationDropdown = AddMenuControl(DefaultControls.CreateDropdown(resources), "AggregationDropdown", null, panel, controlSize, anchorText).GetComponent<Dropdown>();
        if (captureButton == null && strategies.Length > 1 && panel != null)
            captureButton = AddMenuControl(DefaultControls.CreateButton(resources), "CaptureComparisonButton", "Capture aggregations", panel, controlSize, anchorText).GetComponent<Button>();
        if (textureDropdown == null && panel != null)
            textureDropdown = AddMenuControl(DefaultControls.CreateDropdown(resources), "TextureDropdown", null, panel, controlSize, anchorText).GetComponent<Dropdown>();
        if (captureTextureButton == null && panel != null)
            captureTextureButton = AddMenuControl(DefaultControls.CreateButton(resources), "CaptureTextureButton", "Capture texture on/off", panel, controlSize, anchorText).GetComponent<Button>();

        // Performance logger: record a camera path once, then run the benchmark over every condition.
        performanceLogger = GetComponent<PerformanceLogger>();
        if (performanceLogger == null) performanceLogger = gameObject.AddComponent<PerformanceLogger>();
        performanceLogger.visualizer = this;
        if (panel != null)
        {
            Button record = AddMenuControl(DefaultControls.CreateButton(resources), "RecordPathButton", "Record camera path", panel, controlSize, anchorText).GetComponent<Button>();
            Button run = AddMenuControl(DefaultControls.CreateButton(resources), "RunBenchmarkButton", "Run benchmark", panel, controlSize, anchorText).GetComponent<Button>();
            performanceLogger.recordLabel = record.GetComponentInChildren<Text>();
            performanceLogger.runLabel = run.GetComponentInChildren<Text>();
            record.onClick.AddListener(performanceLogger.ToggleRecording);
            run.onClick.AddListener(performanceLogger.ToggleBenchmark);
        }

        SetDeveloperMenu(false);

        if (textureDropdown != null)
        {
            textureDropdown.ClearOptions();
            textureDropdown.AddOptions(new List<string> { "Texture on", "Texture off" });
            textureDropdown.SetValueWithoutNotify(textureOn ? 0 : 1);
            textureDropdown.onValueChanged.AddListener(v => SetTexture(v == 0));
        }
        if (captureTextureButton != null)
        {
            captureTextureButton.onClick.AddListener(() => { if (!capturing) StartCoroutine(CaptureTextureComparison()); });
        }

        if (aggregationDropdown != null)
        {
            aggregationDropdown.ClearOptions();
            aggregationDropdown.AddOptions(new List<string>(strategyNames));
            aggregationDropdown.SetValueWithoutNotify(aggregationIndex);
            aggregationDropdown.onValueChanged.AddListener(SetAggregation);
        }
        if (captureButton != null)
        {
            captureButton.onClick.AddListener(() => { if (!capturing) StartCoroutine(CaptureComparison()); });
        }
    }

    private static GameObject AddMenuControl(GameObject go, string name, string label, Transform panel, Vector2 size, Text style)
    {
        go.name = name;
        go.GetComponent<RectTransform>().SetParent(panel, false);
        LayoutElement le = go.AddComponent<LayoutElement>();
        le.preferredWidth = size.x;
        le.preferredHeight = size.y;
        CopyTextStyle(go, style);
        if (label != null)
        {
            Text text = go.GetComponentInChildren<Text>();
            if (text != null) text.text = label;
        }
        return go;
    }

    /// <summary>Shows or hides the developer panel.</summary>
    public void SetDeveloperMenu(bool open)
    {
        if (developerPanel != null) developerPanel.SetActive(open);
        if (developerMenuLabel != null) developerMenuLabel.text = open ? "Developer -" : "Developer +";
    }

    private static void CopyTextStyle(GameObject root, Text source)
    {
        if (source == null) return;
        foreach (Text t in root.GetComponentsInChildren<Text>(true))
        {
            t.font = source.font;
            t.fontSize = source.fontSize;
            t.color = source.color;
        }
    }


    /// <summary>
    /// Groups the spindles of one level into square XZ tiles and builds one mesh per tile.
    /// </summary>
    private void BuildTiles(SpindleLevel level, List<Footprint> points)
    {
        level.renderRadius = Params.SCALE * Params.maxRenderDistance * Mathf.Sqrt(level.radiusSqMultiplier);
        float tileSize = Mathf.Max(level.renderRadius * tileSizeFraction, 1e-3f);

        level.spindleCount = points.Count;
        GameObject rootObject = new GameObject("Spindles_" + level.name);
        rootObject.transform.SetParent(transform, false);
        level.root = rootObject.transform;

        // Bucket spindles by tile
        Dictionary<Vector2Int, List<int>> buckets = new Dictionary<Vector2Int, List<int>>();
        Vector3[] positions = new Vector3[points.Count];
        for (int i = 0; i < points.Count; i++)
        {
            Footprint point = points[i];
            Vector3 position = Params.LatLong2Unity(point.latitude, point.longitude, point.elevation);
            positions[i] = position;

            // Without tiling every spindle gets its own bucket (baseline for FPS comparison).
            Vector2Int key = useTiles
                ? new Vector2Int(Mathf.FloorToInt(position.x / tileSize), Mathf.FloorToInt(position.z / tileSize))
                : new Vector2Int(i, 0);
            if (!buckets.TryGetValue(key, out List<int> members))
            {
                members = new List<int>();
                buckets[key] = members;
            }
            members.Add(i);
        }

        WaveformTools.SpindleMeshBuffer buffer = new WaveformTools.SpindleMeshBuffer();
        foreach (KeyValuePair<Vector2Int, List<int>> bucket in buckets)
        {
            Vector2Int key = bucket.Key;
            Vector3 tileCenter;
            Rect tileRect;
            if (useTiles)
            {
                tileCenter = new Vector3((key.x + 0.5f) * tileSize, 0f, (key.y + 0.5f) * tileSize);
                tileRect = new Rect(key.x * tileSize, key.y * tileSize, tileSize, tileSize);
            }
            else
            {
                // single spindle: object sits at the spindle, culled by its point distance
                Vector3 p = positions[bucket.Value[0]];
                tileCenter = new Vector3(p.x, 0f, p.z);
                tileRect = new Rect(p.x, p.z, 0f, 0f);
            }

            buffer.Clear();
            foreach (int i in bucket.Value)
            {
                Footprint dataPoint = points[i];
                // calc direction from ground to ISS
                Vector3 slantDirection = WaveformTools.CalculateISSDirection(dataPoint);
                buffer.AppendCylinder(dataPoint.rawWaveformValues, dataPoint.rawWaveformPositions,
                                      slantDirection, appConfig,
                                      positions[i] - tileCenter, level.spindleScale);
            }

            GameObject tileObject = new GameObject($"WaveformTile_{level.name}_{key.x}_{key.y}");
            tileObject.tag = level.tag;
            tileObject.transform.SetParent(level.root, false);
            tileObject.transform.position = tileCenter;

            MeshFilter meshFilter = tileObject.AddComponent<MeshFilter>();
            meshFilter.sharedMesh = buffer.ToMesh(tileObject.name);

            MeshRenderer meshRenderer = tileObject.AddComponent<MeshRenderer>();
            meshRenderer.sharedMaterial = waveformMaterial;
            meshRenderer.enabled = false;

            level.tiles.Add(meshRenderer);
            level.tileRects.Add(tileRect);
        }
    }


    public int GetVizScale()
    {
        return this.gediVizState;
    }

    void ChangeDataScale()
    {
        // Cycle through states: 0 -> 1 -> 2 -> 0
        SetLevel((gediVizState + 1) % VIZ_NUM_STATES);
    }

    /// <summary>Shows one level: 0 = footprints, 1 = clusters, 2 = sub-clusters.</summary>
    public void SetLevel(int level)
    {
        gediVizState = level;
        Text buttonText = toggleDataScale != null ? toggleDataScale.GetComponentInChildren<Text>() : null;
        if (buttonText != null)
        {
            switch (gediVizState)
            {
                case 0: buttonText.text = "Footprints"; break;
                case 1: buttonText.text = "Clusters"; break;
                case 2: buttonText.text = "Sub-Clusters"; break;
            }
        }

        UpdateVisibleObjects();
    }

    /// <summary>Switches to the next aggregation strategy (GMM / Grid), keeping the current level.</summary>
    public void ChangeAggregation()
    {
        if (strategies == null) return;
        if (strategies.Length < 2)
        {
            Debug.LogWarning("Only one aggregation strategy is loaded. Add grid_clusters_bin and grid_subclusters_bin to config.json.");
            return;
        }
        SetAggregation((aggregationIndex + 1) % strategies.Length);
    }

    public void SetAggregation(int index)
    {
        aggregationIndex = index;
        if (aggregationDropdown != null && aggregationDropdown.value != index)
            aggregationDropdown.SetValueWithoutNotify(index);
        UpdateVisibleObjects();
    }

    /// <summary>Short status line ("Grid · clusters") for the on-screen info window.</summary>
    public string StatusText
    {
        get
        {
            if (strategies == null) return "";
            string agg = gediVizState == 0 ? "-" : strategyNames[aggregationIndex];
            return $"Aggregation: {agg} | Level: {LevelNames[gediVizState]} | Texture: {(textureOn ? "on" : "off")}";
        }
    }

    /// <summary>
    /// Saves the current view once per aggregation strategy, from the identical
    /// camera pose, to &lt;data folder&gt;/captures/. Restores the strategy afterwards.
    /// </summary>
    private System.Collections.IEnumerator CaptureComparison()
    {
        int originalIndex = aggregationIndex;
        // Footprints look the same under every strategy, so capture them once.
        int count = gediVizState == 0 ? 1 : strategies.Length;
        yield return CaptureVariants(count, SetAggregation, () => SetAggregation(originalIndex));
    }

    /// <summary>Saves the current view with the spindle texture on and then off.</summary>
    private System.Collections.IEnumerator CaptureTextureComparison()
    {
        bool original = textureOn;
        yield return CaptureVariants(2, v => SetTexture(v == 0), () => SetTexture(original));
    }

    /// <summary>
    /// Shared capture loop: for each variant, applies it, waits for the frame to
    /// render, and saves a PNG named after the site, level, aggregation and texture
    /// state. Everything happens from the identical camera pose; UI is hidden.
    /// </summary>
    private System.Collections.IEnumerator CaptureVariants(int count, Action<int> apply, Action restore)
    {
        capturing = true;

        string folder = Path.Combine(GetDataFolder(), "captures");
        Directory.CreateDirectory(folder);
        string site = new DirectoryInfo(GetDataFolder()).Name;
        string stamp = DateTime.Now.ToString("yyyyMMdd_HHmmss");

        List<Canvas> hiddenCanvases = new List<Canvas>();
        if (hideUIDuringCapture)
        {
            foreach (Canvas canvas in FindObjectsByType<Canvas>(FindObjectsSortMode.None))
            {
                if (canvas.enabled) { canvas.enabled = false; hiddenCanvases.Add(canvas); }
            }
        }
        FrameRateDisplay.SuppressDraw = hideUIDuringCapture;

        for (int v = 0; v < count; v++)
        {
            apply(v);
            yield return null;                 // let the changes apply
            yield return new WaitForEndOfFrame();

            Texture2D shot = ScreenCapture.CaptureScreenshotAsTexture(captureSuperSize);
            string agg = gediVizState == 0 ? "all" : strategyNames[aggregationIndex].ToLowerInvariant();
            string tex = textureOn ? "texture-on" : "texture-off";
            string file = Path.Combine(folder, $"{site}_{LevelNames[gediVizState]}_{agg}_{tex}_{stamp}.png");
            File.WriteAllBytes(file, shot.EncodeToPNG());
            Destroy(shot);
            Debug.Log("Saved capture: " + file);
        }

        foreach (Canvas canvas in hiddenCanvases) canvas.enabled = true;
        FrameRateDisplay.SuppressDraw = false;
        restore();
        capturing = false;
    }

    /// <summary>Turns the spindles' noise texture on or off (runtime material copy only).</summary>
    public void SetTexture(bool on)
    {
        textureOn = on;
        if (waveformMaterial != null) waveformMaterial.SetFloat("_UseNoise", on ? 1f : 0f);
        if (textureDropdown != null && textureDropdown.value != (on ? 0 : 1))
            textureDropdown.SetValueWithoutNotify(on ? 0 : 1);
    }

    /// <summary>
    /// The single place that decides which spindle tiles are drawn: tiles of the
    /// active level within its render radius of the camera are on, everything
    /// else is off. Unity's frustum culling then handles the on-screen test per tile.
    /// </summary>
    public void UpdateVisibleObjects()
    {
        if (strategies == null || Camera.main == null) return;

        Vector3 cameraPosition = Camera.main.transform.position;
        SpindleLevel activeLevel = strategies[aggregationIndex][gediVizState];
        int active = 0;

        for (int l = 0; l < allLevels.Count; l++)
        {
            SpindleLevel level = allLevels[l];
            bool isActiveLevel = (level == activeLevel);
            float radiusSq = level.renderRadius * level.renderRadius;

            for (int t = 0; t < level.tiles.Count; t++)
            {
                bool inView = false;
                if (isActiveLevel)
                {
                    // distance from the camera to the nearest point of the tile, in XZ
                    Rect rect = level.tileRects[t];
                    // (two-argument Max avoids the params-array allocation of the 3-arg overload)
                    float dx = Mathf.Max(Mathf.Max(rect.xMin - cameraPosition.x, cameraPosition.x - rect.xMax), 0f);
                    float dz = Mathf.Max(Mathf.Max(rect.yMin - cameraPosition.z, cameraPosition.z - rect.yMax), 0f);
                    inView = (dx * dx + dz * dz) < radiusSq;
                }

                Renderer tile = level.tiles[t];
                if (tile.enabled != inView)
                    tile.enabled = inView;
                if (inView) active++;
            }
        }
        ActiveRenderers = active;
    }



}

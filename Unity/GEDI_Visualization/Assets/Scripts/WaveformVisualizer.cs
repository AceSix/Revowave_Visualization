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

    private AppConfig appConfig;

    /// <summary>
    /// One aggregation level (footprints, clusters or sub-clusters), drawn as a set
    /// of tile meshes. Each tile is one GameObject and one draw call.
    /// </summary>
    private class SpindleLevel
    {
        public string tag;
        public float spindleScale;        // localScale the spindles used to get
        public float radiusSqMultiplier;  // the level's render radius² relative to footprints
        public float renderRadius;        // in Unity units, set when tiles are built
        public Transform root;
        public readonly List<Renderer> tiles = new List<Renderer>();
        public readonly List<Rect> tileRects = new List<Rect>(); // XZ extent of each tile
    }

    // Indexed by gediVizState: 0 = footprints, 1 = clusters, 2 = sub-clusters
    private SpindleLevel[] levels;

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

            dataManager.LoadData(appConfig);


            VisualizeData(this.dataManager.GetFootprints(),
                          this.dataManager.GetSubclusters(),
                          this.dataManager.GetClusters());

            terrainManager.LoadTexture(appConfig.terrain_texture);
            terrainManager.LoadTandemX(appConfig.dem_file);
            terrainManager.CreateTerrainTandemX();
            terrainManager.CreateTerrainMeshDELNET(this.dataManager.GetFootprints());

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
        // Render radius multipliers (on the squared radius) are the ones the
        // per-object culling used before: clusters x100, sub-clusters x10.
        SpindleLevel footprintLevel  = new SpindleLevel { tag = "footprint",  spindleScale = 1f,  radiusSqMultiplier = 1f };
        SpindleLevel clusterLevel    = new SpindleLevel { tag = "cluster",    spindleScale = 30f, radiusSqMultiplier = 100f };
        SpindleLevel subclusterLevel = new SpindleLevel { tag = "subcluster", spindleScale = 10f, radiusSqMultiplier = 10f };

        levels = new SpindleLevel[] { footprintLevel, clusterLevel, subclusterLevel };

        float t0 = Time.realtimeSinceStartup;
        BuildTiles(footprintLevel, footprints);
        BuildTiles(subclusterLevel, subclusters);
        BuildTiles(clusterLevel, clusters);
        Debug.Log($"Spindle tiles built in {Time.realtimeSinceStartup - t0:F1}s: " +
                  $"footprints {footprints.Count} -> {footprintLevel.tiles.Count} tiles, " +
                  $"sub-clusters {subclusters.Count} -> {subclusterLevel.tiles.Count} tiles, " +
                  $"clusters {clusters.Count} -> {clusterLevel.tiles.Count} tiles");

        if (toggleDataScale != null)
            toggleDataScale.onClick.AddListener(ChangeDataScale);
    }


    /// <summary>
    /// Groups the spindles of one level into square XZ tiles and builds one mesh per tile.
    /// </summary>
    private void BuildTiles(SpindleLevel level, List<Footprint> points)
    {
        level.renderRadius = Params.SCALE * Params.maxRenderDistance * Mathf.Sqrt(level.radiusSqMultiplier);
        float tileSize = Mathf.Max(level.renderRadius * tileSizeFraction, 1e-3f);

        GameObject rootObject = new GameObject("Spindles_" + level.tag);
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

            Vector2Int key = new Vector2Int(Mathf.FloorToInt(position.x / tileSize),
                                            Mathf.FloorToInt(position.z / tileSize));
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
            Vector3 tileCenter = new Vector3((key.x + 0.5f) * tileSize, 0f, (key.y + 0.5f) * tileSize);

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

            GameObject tileObject = new GameObject($"WaveformTile_{level.tag}_{key.x}_{key.y}");
            tileObject.tag = level.tag;
            tileObject.transform.SetParent(level.root, false);
            tileObject.transform.position = tileCenter;

            MeshFilter meshFilter = tileObject.AddComponent<MeshFilter>();
            meshFilter.sharedMesh = buffer.ToMesh(tileObject.name);

            MeshRenderer meshRenderer = tileObject.AddComponent<MeshRenderer>();
            meshRenderer.sharedMaterial = waveformMaterial;
            meshRenderer.enabled = false;

            level.tiles.Add(meshRenderer);
            level.tileRects.Add(new Rect(key.x * tileSize, key.y * tileSize, tileSize, tileSize));
        }
    }


    public int GetVizScale()
    {
        return this.gediVizState;
    }

    void ChangeDataScale()
    {
        // Cycle through states: 0 -> 1 -> 2 -> 0
        gediVizState = (gediVizState + 1) % VIZ_NUM_STATES;
        Text buttonText = toggleDataScale.GetComponentInChildren<Text>();

        switch (gediVizState)
        {
            case 0: buttonText.text = "Footprints"; break;
            case 1: buttonText.text = "Clusters"; break;
            case 2: buttonText.text = "Sub-Clusters"; break;
        }

        UpdateVisibleObjects();
    }

    /// <summary>
    /// The single place that decides which spindle tiles are drawn: tiles of the
    /// active level within its render radius of the camera are on, everything
    /// else is off. Unity's frustum culling then handles the on-screen test per tile.
    /// </summary>
    public void UpdateVisibleObjects()
    {
        if (levels == null || Camera.main == null) return;

        Vector3 cameraPosition = Camera.main.transform.position;

        for (int l = 0; l < levels.Length; l++)
        {
            SpindleLevel level = levels[l];
            bool isActiveLevel = (l == gediVizState);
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
            }
        }
    }



}

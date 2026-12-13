using UnityEngine;
using UnityEngine.UI;
using Unity.Profiling;

using System;
using System.IO;
using System.Text;
using System.Linq;
using System.Globalization;
using System.Collections;
using System.Collections.Generic;

using GEDIGlobals;

/// <summary>
/// Repeatable rendering benchmark for the paper.
///
/// 1. "Record camera path": fly the camera as usual; the pose is stored every frame
///    and saved to &lt;data folder&gt;/perf/camera_path.json when you stop.
/// 2. "Run benchmark": replays that path, in real time, for every condition
///    (level x aggregation x texture), after a warm-up, several times each, with
///    VSync off. Writes per-frame and summary CSVs plus a system-info JSON to
///    &lt;data folder&gt;/perf/. Click again to stop early (data so far is kept).
///
/// Measure in a standalone build. Draw calls, SetPass calls and triangles come from
/// Unity's render counters, which only report in the Editor and in Development
/// builds; frame times are valid in any build.
/// </summary>
public class PerformanceLogger : MonoBehaviour
{
    [HideInInspector] public WaveformVisualizer visualizer;
    [HideInInspector] public Text recordLabel;
    [HideInInspector] public Text runLabel;

    [Header("Benchmark")]
    [Tooltip("Seconds spent at the path's start pose before each condition is measured.")]
    public float warmupSeconds = 3f;
    [Tooltip("How many times the path is replayed per condition.")]
    [Range(1, 10)] public int repeats = 3;
    [Tooltip("Also measure every condition with the spindle texture off.")]
    public bool includeTextureOff = true;
    [Tooltip("Hide the UI while measuring, so only the scene is timed.")]
    public bool hideUI = true;
    [Tooltip("Camera distance (m) that triggers a culling update; the same as the mouse camera controller.")]
    public float cullingThresholdMeters = 100f;

    [Serializable]
    private class CameraPath
    {
        public List<float> t = new List<float>();
        public List<Vector3> p = new List<Vector3>();
        public List<Quaternion> r = new List<Quaternion>();
        public float Duration => t.Count > 0 ? t[t.Count - 1] : 0f;
    }

    private struct FrameSample
    {
        public int repeat, frame;
        public float time, frameMs, cpuMs, gpuMs;
        public long drawCalls, setPass, triangles, memory;
        public int renderers;
    }

    private struct Condition
    {
        public int level, aggregation;
        public bool texture;
        public string Name(WaveformVisualizer v) =>
            $"{WaveformVisualizer.GetLevelName(level)}_{(level == 0 ? "all" : v.GetStrategyName(aggregation).ToLowerInvariant())}_texture-{(texture ? "on" : "off")}";
    }

    private bool recording, running, cancel;
    private CameraPath recorded;
    private float recordStart;

    private string PerfFolder => Path.Combine(visualizer.GetDataFolder(), "perf");
    private string PathFile => Path.Combine(PerfFolder, "camera_path.json");

    // ------------------------------------------------------------------ recording

    public void ToggleRecording()
    {
        if (running || visualizer == null) return;
        if (!recording)
        {
            recorded = new CameraPath();
            recordStart = Time.unscaledTime;
            recording = true;
        }
        else
        {
            recording = false;
            if (recorded.t.Count < 2)
            {
                SetLabel(recordLabel, "Path too short, record again");
                return;
            }
            Directory.CreateDirectory(PerfFolder);
            File.WriteAllText(PathFile, JsonUtility.ToJson(recorded));
            Debug.Log($"Saved camera path ({recorded.Duration:F1}s, {recorded.t.Count} poses): {PathFile}");
            SetLabel(recordLabel, $"Record camera path (saved {recorded.Duration:F0}s)");
        }
    }

    void Update()
    {
        if (!recording || Camera.main == null) return;
        Transform cam = Camera.main.transform;
        recorded.t.Add(Time.unscaledTime - recordStart);
        recorded.p.Add(cam.position);
        recorded.r.Add(cam.rotation);
        SetLabel(recordLabel, $"Stop recording ({recorded.Duration:F0}s)");
    }

    // ------------------------------------------------------------------ benchmark

    public void ToggleBenchmark()
    {
        if (visualizer == null || recording) return;
        if (running) { cancel = true; SetLabel(runLabel, "Stopping..."); return; }
        if (!visualizer.IsReady || visualizer.IsCapturing) return;
        if (!File.Exists(PathFile))
        {
            SetLabel(runLabel, "Record a camera path first");
            return;
        }
        StartCoroutine(RunBenchmark(JsonUtility.FromJson<CameraPath>(File.ReadAllText(PathFile))));
    }

    private List<Condition> BuildConditions()
    {
        List<Condition> list = new List<Condition>();
        bool[] textures = includeTextureOff ? new[] { true, false } : new[] { true };
        foreach (bool tex in textures)
        {
            list.Add(new Condition { level = 0, aggregation = 0, texture = tex });   // footprints: same under every strategy
            for (int level = 1; level < visualizer.LevelCount; level++)
                for (int a = 0; a < visualizer.StrategyCount; a++)
                    list.Add(new Condition { level = level, aggregation = a, texture = tex });
        }
        return list;
    }

    private IEnumerator RunBenchmark(CameraPath path)
    {
        running = true;
        cancel = false;
        Camera cam = Camera.main;
        Transform camT = cam.transform;

        // ---- remember everything we change
        int origLevel = visualizer.CurrentLevel, origAgg = visualizer.CurrentAggregation;
        bool origTex = visualizer.TextureOn;
        Vector3 origPos = camT.position;
        Quaternion origRot = camT.rotation;
        int origVSync = QualitySettings.vSyncCount, origTarget = Application.targetFrameRate;
        List<Behaviour> disabled = new List<Behaviour>();
        foreach (CameraControllerMouse c in FindObjectsByType<CameraControllerMouse>(FindObjectsSortMode.None))
            if (c.enabled) { c.enabled = false; disabled.Add(c); }
        List<Canvas> hidden = new List<Canvas>();
        if (hideUI)
        {
            foreach (Canvas c in FindObjectsByType<Canvas>(FindObjectsSortMode.None))
                if (c.enabled) { c.enabled = false; hidden.Add(c); }
            FrameRateDisplay.SuppressDraw = true;
        }
        QualitySettings.vSyncCount = 0;
        Application.targetFrameRate = -1;

        string site = new DirectoryInfo(visualizer.GetDataFolder()).Name;
        string stamp = DateTime.Now.ToString("yyyyMMdd_HHmmss");
        Directory.CreateDirectory(PerfFolder);
        string prefix = Path.Combine(PerfFolder, $"{site}_{stamp}");
        List<Condition> conditions = BuildConditions();
        List<string> summaryRows = new List<string>();

        ProfilerRecorder drawRec = ProfilerRecorder.StartNew(ProfilerCategory.Render, "Draw Calls Count");
        ProfilerRecorder setPassRec = ProfilerRecorder.StartNew(ProfilerCategory.Render, "SetPass Calls Count");
        ProfilerRecorder triRec = ProfilerRecorder.StartNew(ProfilerCategory.Render, "Triangles Count");
        ProfilerRecorder memRec = ProfilerRecorder.StartNew(ProfilerCategory.Memory, "Total Used Memory");
        FrameTiming[] timing = new FrameTiming[1];
        float cullThreshold = cullingThresholdMeters * Params.SCALE;

        using (StreamWriter frames = new StreamWriter(prefix + "_frames.csv"))
        {
            frames.WriteLine("condition,level,aggregation,texture,repeat,frame,time_s,frame_ms,cpu_ms,gpu_ms,draw_calls,setpass_calls,triangles,active_renderers,memory_mb");

            for (int ci = 0; ci < conditions.Count && !cancel; ci++)
            {
                Condition cond = conditions[ci];
                string name = cond.Name(visualizer);
                visualizer.SetAggregation(cond.aggregation);
                visualizer.SetTexture(cond.texture);
                SetPose(camT, path, 0f);
                visualizer.SetLevel(cond.level);   // also runs culling at the start pose

                // ---- warm-up at the start pose
                float w = 0f;
                while (w < warmupSeconds && !cancel)
                {
                    SetLabel(runLabel, $"Stop ({ci + 1}/{conditions.Count} {name}, warm-up)");
                    yield return null;
                    w += Time.unscaledDeltaTime;
                }

                List<FrameSample> samples = new List<FrameSample>();
                for (int r = 0; r < repeats && !cancel; r++)
                {
                    float t = 0f;
                    int frame = 0, idx = 0;
                    SetPose(camT, path, 0f);
                    Vector3 lastCull = camT.position;
                    visualizer.UpdateVisibleObjects();
                    yield return null;   // the first frame after a jump back to the start is not measured

                    while (t <= path.Duration && !cancel)
                    {
                        SetLabel(runLabel, $"Stop ({ci + 1}/{conditions.Count} {name}, run {r + 1}/{repeats})");
                        idx = SetPose(camT, path, t, idx);
                        if ((camT.position - lastCull).sqrMagnitude > cullThreshold * cullThreshold)
                        {
                            lastCull = camT.position;
                            visualizer.UpdateVisibleObjects();
                        }
                        yield return null;

                        float dt = Time.unscaledDeltaTime;
                        t += dt;
                        FrameTimingManager.CaptureFrameTimings();
                        bool hasTiming = FrameTimingManager.GetLatestTimings(1, timing) > 0;
                        samples.Add(new FrameSample
                        {
                            repeat = r, frame = frame++, time = t, frameMs = dt * 1000f,
                            cpuMs = hasTiming ? (float)timing[0].cpuFrameTime : float.NaN,
                            gpuMs = hasTiming ? (float)timing[0].gpuFrameTime : float.NaN,
                            drawCalls = drawRec.Valid ? drawRec.LastValue : -1,
                            setPass = setPassRec.Valid ? setPassRec.LastValue : -1,
                            triangles = triRec.Valid ? triRec.LastValue : -1,
                            memory = memRec.Valid ? memRec.LastValue : -1,
                            renderers = visualizer.ActiveRenderers,
                        });
                    }
                }

                string agg = cond.level == 0 ? "all" : visualizer.GetStrategyName(cond.aggregation);
                string tex = cond.texture ? "on" : "off";
                foreach (FrameSample s in samples)
                {
                    frames.WriteLine(string.Join(",", name, WaveformVisualizer.GetLevelName(cond.level), agg, tex,
                        I(s.repeat), I(s.frame), F(s.time), F(s.frameMs), F(s.cpuMs), F(s.gpuMs),
                        L(s.drawCalls), L(s.setPass), L(s.triangles), I(s.renderers),
                        s.memory >= 0 ? F(s.memory / 1048576f) : ""));
                }
                frames.Flush();
                if (samples.Count > 0)
                    summaryRows.Add(Summarize(name, cond, agg, tex, samples));
            }
        }

        drawRec.Dispose(); setPassRec.Dispose(); triRec.Dispose(); memRec.Dispose();

        File.WriteAllLines(prefix + "_summary.csv", new[] { SummaryHeader }.Concat(summaryRows));
        File.WriteAllText(prefix + "_system.json", SystemInfoJson(site, path, conditions.Count));
        Debug.Log($"Benchmark {(cancel ? "stopped early" : "finished")}: {prefix}_summary.csv");

        // ---- restore
        QualitySettings.vSyncCount = origVSync;
        Application.targetFrameRate = origTarget;
        foreach (Canvas c in hidden) c.enabled = true;
        FrameRateDisplay.SuppressDraw = false;
        foreach (Behaviour b in disabled) b.enabled = true;
        camT.SetPositionAndRotation(origPos, origRot);
        visualizer.SetAggregation(origAgg);
        visualizer.SetTexture(origTex);
        visualizer.SetLevel(origLevel);

        SetLabel(runLabel, cancel ? "Run benchmark (stopped, partial saved)" : "Run benchmark (saved)");
        running = false;
    }

    /// <summary>Puts the camera at the path pose for time t; returns the segment index to start from next time.</summary>
    private static int SetPose(Transform cam, CameraPath path, float t, int start = 0)
    {
        int n = path.t.Count;
        int i = Mathf.Clamp(start, 0, n - 2);
        while (i < n - 2 && path.t[i + 1] < t) i++;
        float span = path.t[i + 1] - path.t[i];
        float u = span > 0f ? Mathf.Clamp01((t - path.t[i]) / span) : 1f;
        cam.SetPositionAndRotation(Vector3.Lerp(path.p[i], path.p[i + 1], u),
                                   Quaternion.Slerp(path.r[i], path.r[i + 1], u));
        return i;
    }

    // ------------------------------------------------------------------ summary

    private const string SummaryHeader =
        "condition,level,aggregation,texture,spindles,renderers_in_level,frames,repeats," +
        "mean_ms,median_ms,p95_ms,p99_ms,max_ms,mean_fps,median_fps,low1pct_fps,fps_sd_across_repeats," +
        "mean_cpu_ms,mean_gpu_ms,mean_draw_calls,mean_setpass_calls,mean_triangles,mean_active_renderers,peak_memory_mb";

    private string Summarize(string name, Condition cond, string agg, string tex, List<FrameSample> s)
    {
        float[] ms = s.Select(x => x.frameMs).OrderBy(x => x).ToArray();
        float mean = ms.Average();
        int worst = Mathf.Max(1, ms.Length / 100);
        float worstMean = ms.Skip(ms.Length - worst).Average();
        float[] repeatFps = s.GroupBy(x => x.repeat).Select(g => 1000f / g.Average(x => x.frameMs)).ToArray();
        float fpsMean = repeatFps.Average();
        float fpsSd = repeatFps.Length > 1
            ? Mathf.Sqrt(repeatFps.Sum(f => (f - fpsMean) * (f - fpsMean)) / (repeatFps.Length - 1)) : 0f;

        return string.Join(",",
            name, WaveformVisualizer.GetLevelName(cond.level), agg, tex,
            I(visualizer.GetSpindleCount(cond.aggregation, cond.level)),
            I(visualizer.GetRendererCount(cond.aggregation, cond.level)),
            I(ms.Length), I(repeatFps.Length),
            F(mean), F(Percentile(ms, 0.5f)), F(Percentile(ms, 0.95f)), F(Percentile(ms, 0.99f)), F(ms[ms.Length - 1]),
            F(1000f / mean), F(1000f / Percentile(ms, 0.5f)), F(1000f / worstMean), F(fpsSd),
            F(MeanValid(s.Select(x => x.cpuMs))), F(MeanValid(s.Select(x => x.gpuMs))),
            F(MeanValid(s.Select(x => (float)x.drawCalls))), F(MeanValid(s.Select(x => (float)x.setPass))),
            F(MeanValid(s.Select(x => (float)x.triangles))), F((float)s.Average(x => x.renderers)),
            s.Any(x => x.memory >= 0) ? F(s.Max(x => x.memory) / 1048576f) : "");
    }

    private static float Percentile(float[] sorted, float q)
    {
        float pos = q * (sorted.Length - 1);
        int lo = Mathf.FloorToInt(pos), hi = Mathf.Min(lo + 1, sorted.Length - 1);
        return Mathf.Lerp(sorted[lo], sorted[hi], pos - lo);
    }

    /// <summary>Mean of the values that were reported (NaN, negative or zero = counter not available).</summary>
    private static float MeanValid(IEnumerable<float> values)
    {
        float[] v = values.Where(x => !float.IsNaN(x) && x > 0f).ToArray();
        return v.Length > 0 ? v.Average() : float.NaN;
    }

    private string SystemInfoJson(string site, CameraPath path, int conditionCount)
    {
        StringBuilder sb = new StringBuilder("{\n");
        void Add(string key, string value, bool quote = true) =>
            sb.Append($"  \"{key}\": {(quote ? "\"" + Esc(value) + "\"" : value)},\n");

        Add("site", site);
        Add("timestamp", DateTime.Now.ToString("s"));
        Add("unity_version", Application.unityVersion);
        Add("platform", Application.platform.ToString());
        Add("is_editor", Application.isEditor ? "true" : "false", false);
        Add("development_build", Debug.isDebugBuild ? "true" : "false", false);
        Add("os", SystemInfo.operatingSystem);
        Add("cpu", SystemInfo.processorType);
        Add("cpu_threads", I(SystemInfo.processorCount), false);
        Add("ram_mb", I(SystemInfo.systemMemorySize), false);
        Add("gpu", SystemInfo.graphicsDeviceName);
        Add("graphics_api", SystemInfo.graphicsDeviceType.ToString());
        Add("gpu_memory_mb", I(SystemInfo.graphicsMemorySize), false);
        Add("screen", $"{Screen.width}x{Screen.height}");
        Add("render_scale", F(ScalableBufferManager.widthScaleFactor), false);
        Add("quality_level", QualitySettings.names[QualitySettings.GetQualityLevel()]);
        Add("vsync_during_benchmark", "0", false);
        Add("tiling", visualizer.UsesTiles ? "true" : "false", false);
        Add("data_load_s", F(visualizer.DataLoadSeconds), false);
        Add("mesh_build_s", F(visualizer.MeshBuildSeconds), false);
        Add("terrain_build_s", F(visualizer.TerrainSeconds), false);
        Add("path_duration_s", F(path.Duration), false);
        Add("warmup_s", F(warmupSeconds), false);
        Add("repeats", I(repeats), false);
        Add("conditions", I(conditionCount), false);
        Add("stopped_early", cancel ? "true" : "false", false);

        sb.Append("  \"levels\": [\n");
        List<string> rows = new List<string>();
        for (int a = 0; a < visualizer.StrategyCount; a++)
            for (int l = 0; l < visualizer.LevelCount; l++)
                rows.Add($"    {{\"aggregation\": \"{Esc(visualizer.GetStrategyName(a))}\", \"level\": \"{WaveformVisualizer.GetLevelName(l)}\", " +
                         $"\"spindles\": {visualizer.GetSpindleCount(a, l)}, \"renderers\": {visualizer.GetRendererCount(a, l)}}}");
        sb.Append(string.Join(",\n", rows)).Append("\n  ]\n}\n");
        return sb.ToString();
    }

    // ------------------------------------------------------------------ helpers

    private static string F(float v) => float.IsNaN(v) ? "" : v.ToString("0.###", CultureInfo.InvariantCulture);
    private static string I(int v) => v.ToString(CultureInfo.InvariantCulture);
    private static string L(long v) => v >= 0 ? v.ToString(CultureInfo.InvariantCulture) : "";
    private static string Esc(string s) => (s ?? "").Replace("\\", "\\\\").Replace("\"", "\\\"");
    private static void SetLabel(Text label, string text) { if (label != null) label.text = text; }
}

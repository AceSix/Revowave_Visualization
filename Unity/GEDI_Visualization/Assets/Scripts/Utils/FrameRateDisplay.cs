using UnityEngine;

/// <summary>
/// On-screen info window with the frame rate and frame time.
/// Creates itself when any scene starts, so no scene setup is needed.
/// Press F1 to show or hide it.
/// </summary>
public class FrameRateDisplay : MonoBehaviour
{
    [Tooltip("Seconds over which the frame rate is averaged")]
    public float sampleWindow = 0.5f;
    public KeyCode toggleKey = KeyCode.F1;
    public bool visible = true;

    /// <summary>Set while screenshots are taken so the window stays out of them.</summary>
    public static bool SuppressDraw = false;

    private WaveformVisualizer visualizer;

    private int frames;
    private float elapsed;
    private float worstFrame;

    private float fps;
    private float avgMs;
    private float worstMs;

    private GUIStyle style;
    private Rect windowRect = new Rect(10, 10, 270, 80);

    [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
    private static void CreateInstance()
    {
        if (FindAnyObjectByType<FrameRateDisplay>() != null) return;
        GameObject go = new GameObject("FrameRateDisplay");
        go.AddComponent<FrameRateDisplay>();
        DontDestroyOnLoad(go);
    }

    void Update()
    {
        if (Input.GetKeyDown(toggleKey)) visible = !visible;

        float dt = Time.unscaledDeltaTime;
        frames++;
        elapsed += dt;
        if (dt > worstFrame) worstFrame = dt;

        if (elapsed >= sampleWindow)
        {
            fps = frames / elapsed;
            avgMs = 1000f * elapsed / frames;
            worstMs = 1000f * worstFrame;
            frames = 0;
            elapsed = 0f;
            worstFrame = 0f;
        }
    }

    void OnGUI()
    {
        if (!visible || SuppressDraw) return;
        if (visualizer == null) visualizer = FindAnyObjectByType<WaveformVisualizer>();
        windowRect.height = (visualizer != null && visualizer.StatusText != "") ? 100 : 80;
        windowRect.width = (visualizer != null && visualizer.StatusText != "") ? 430 : 270;
        windowRect = GUI.Window(GetInstanceID(), windowRect, DrawWindow, "Info");
    }

    private void DrawWindow(int id)
    {
        if (style == null)
        {
            style = new GUIStyle(GUI.skin.label) { fontSize = 14 };
        }

        style.normal.textColor = fps >= 60f ? Color.green : (fps >= 30f ? Color.yellow : Color.red);
        GUILayout.Label($"FPS: {fps:F1}", style);

        style.normal.textColor = Color.white;
        GUILayout.Label($"Frame: {avgMs:F1} ms (worst {worstMs:F1} ms)", style);

        if (visualizer != null && visualizer.StatusText != "")
            GUILayout.Label(visualizer.StatusText, style);

        GUI.DragWindow();
    }
}

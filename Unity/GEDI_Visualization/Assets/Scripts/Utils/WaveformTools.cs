using UnityEngine;
using System;
using System.Collections.Generic;
using GEDIGlobals;

public class WaveformTools
{
    /// <summary>
    /// Vertex and index buffers that several spindles can be appended into,
    /// so a whole tile of spindles becomes a single mesh and a single draw call.
    /// </summary>
    public class SpindleMeshBuffer
    {
        public readonly List<Vector3> vertices = new List<Vector3>();
        public readonly List<int> triangles = new List<int>();
        public readonly List<Vector2> uvs = new List<Vector2>();      // uv0: ring angle, height ratio
        public readonly List<Vector2> heights = new List<Vector2>();  // uv1: physical height in meters
        public readonly List<Vector2> localXZ = new List<Vector2>();  // uv2: spindle-local XZ, used by the shader

        public int SpindleCount { get; private set; }
        public bool IsEmpty => vertices.Count == 0;

        public void Clear()
        {
            vertices.Clear();
            triangles.Clear();
            uvs.Clear();
            heights.Clear();
            localXZ.Clear();
            SpindleCount = 0;
        }

        /// <summary>
        /// Appends one spindle. Its local geometry is scaled uniformly by
        /// <paramref name="scale"/> and moved by <paramref name="offset"/>,
        /// which matches what a separate GameObject at that position and
        /// localScale would have drawn.
        /// </summary>
        public void AppendCylinder(float[] rawWaveform, float[] rawPositions, Vector3 slantDirection,
                                   AppConfig appConfig, Vector3 offset, float scale)
        {
            ValidateInputs(rawWaveform, rawPositions, appConfig);

            int circleResolution = appConfig.RevolutionResolution;
            float angleIncrement = Mathf.PI * 2f / circleResolution;
            int baseVertex = vertices.Count;

            // Build rings
            for (int i = 0; i < rawWaveform.Length; i++)
            {
                float y = rawPositions[i] * appConfig.VerticalSCALE;
                Vector3 slantOffset = slantDirection * y;

                float radius = rawWaveform[i] * appConfig.RadiusScale * 25.0f;

                // Optional: clamp negative / invalid radii
                if (float.IsNaN(radius) || float.IsInfinity(radius))
                    radius = 0f;

                if (radius < 0f)
                    radius = 0f;

                for (int j = 0; j < circleResolution; j++)
                {
                    float angle = j * angleIncrement;
                    float x = radius * Mathf.Cos(angle);
                    float z = radius * Mathf.Sin(angle);

                    Vector3 local = new Vector3(x + slantOffset.x, y, z + slantOffset.z);
                    AddVertex(local, offset, scale,
                              new Vector2(j / (float)circleResolution, (rawPositions[i] - 10f) / 80f),
                              rawPositions[i]);
                }
            }

            int ringCount = rawWaveform.Length;

            // Side faces
            for (int i = 0; i < ringCount - 1; i++)
            {
                int baseIndex = baseVertex + i * circleResolution;
                int nextBaseIndex = baseVertex + (i + 1) * circleResolution;

                for (int j = 0; j < circleResolution; j++)
                {
                    int nextJ = (j + 1) % circleResolution;

                    int a = baseIndex + j;
                    int b = baseIndex + nextJ;
                    int c = nextBaseIndex + j;
                    int d = nextBaseIndex + nextJ;

                    triangles.Add(a);
                    triangles.Add(c);
                    triangles.Add(b);

                    triangles.Add(b);
                    triangles.Add(c);
                    triangles.Add(d);
                }
            }

            // Real cap center vertices
            int bottomCenterIndex = vertices.Count;
            {
                float y = rawPositions[0] * appConfig.VerticalSCALE;
                Vector3 slantOffset = slantDirection * y;
                AddVertex(new Vector3(slantOffset.x, y, slantOffset.z), offset, scale,
                          new Vector2(0.5f, 0.5f), rawPositions[0]);
            }

            int topCenterIndex = vertices.Count;
            {
                int last = ringCount - 1;
                float y = rawPositions[last] * appConfig.VerticalSCALE;
                Vector3 slantOffset = slantDirection * y;
                AddVertex(new Vector3(slantOffset.x, y, slantOffset.z), offset, scale,
                          new Vector2(0.5f, 0.5f), rawPositions[last]);
            }

            // Bottom cap
            int bottomRingStart = baseVertex;
            for (int j = 0; j < circleResolution; j++)
            {
                int nextJ = (j + 1) % circleResolution;
                triangles.Add(bottomCenterIndex);
                triangles.Add(bottomRingStart + j);
                triangles.Add(bottomRingStart + nextJ);
            }

            // Top cap
            int topRingStart = baseVertex + (ringCount - 1) * circleResolution;
            for (int j = 0; j < circleResolution; j++)
            {
                int nextJ = (j + 1) % circleResolution;
                triangles.Add(topCenterIndex);
                triangles.Add(topRingStart + nextJ);
                triangles.Add(topRingStart + j);
            }

            SpindleCount++;
        }

        private void AddVertex(Vector3 local, Vector3 offset, float scale, Vector2 uv, float heightMeters)
        {
            vertices.Add(offset + local * scale);
            uvs.Add(uv);
            heights.Add(new Vector2(heightMeters, 0f));
            // Unscaled local XZ, i.e. the object-space position a standalone spindle had.
            localXZ.Add(new Vector2(local.x, local.z));
        }

        public Mesh ToMesh(string name)
        {
            int vertexCount = vertices.Count;
            if (triangles.Count % 3 != 0)
            {
                throw new Exception($"Triangle list length is not divisible by 3: {triangles.Count}");
            }

            for (int i = 0; i < triangles.Count; i++)
            {
                int idx = triangles[i];
                if (idx < 0 || idx >= vertexCount)
                {
                    throw new Exception(
                        $"Triangle index out of range at triangles[{i}] = {idx}, vertexCount = {vertexCount}");
                }
            }

            if (uvs.Count != vertexCount || heights.Count != vertexCount || localXZ.Count != vertexCount)
            {
                throw new Exception(
                    $"Attribute count mismatch. vertices={vertexCount}, uv={uvs.Count}, uv2={heights.Count}, uv3={localXZ.Count}");
            }

            Mesh unityMesh = new Mesh();
            unityMesh.name = name;
            unityMesh.indexFormat = UnityEngine.Rendering.IndexFormat.UInt32;

            unityMesh.SetVertices(vertices);
            unityMesh.SetUVs(0, uvs);
            unityMesh.SetUVs(1, heights);
            unityMesh.SetUVs(2, localXZ);
            unityMesh.SetTriangles(triangles, 0, true);
            // Spindles share no vertices, so normals come out the same as for separate meshes.
            unityMesh.RecalculateNormals();
            unityMesh.RecalculateBounds();

            return unityMesh;
        }
    }

    private static void ValidateInputs(float[] rawWaveform, float[] rawPositions, AppConfig appConfig)
    {
        if (rawWaveform == null) throw new ArgumentNullException(nameof(rawWaveform));
        if (rawPositions == null) throw new ArgumentNullException(nameof(rawPositions));

        if (rawWaveform.Length != rawPositions.Length)
        {
            throw new ArgumentException(
                $"rawWaveform.Length ({rawWaveform.Length}) != rawPositions.Length ({rawPositions.Length})");
        }

        if (rawWaveform.Length < 2)
        {
            throw new ArgumentException(
                $"Need at least 2 waveform samples to build a cylinder, got {rawWaveform.Length}");
        }

        if (appConfig.RevolutionResolution < 3)
        {
            throw new ArgumentException(
                $"appConfig.RevolutionResolution must be >= 3, got {appConfig.RevolutionResolution}");
        }
    }

    /// <summary>Builds a standalone mesh for a single spindle.</summary>
    public static Mesh GenerateCylinderMesh(float[] rawWaveform, float[] rawPositions, Vector3 slantDirection, AppConfig appConfig)
    {
        SpindleMeshBuffer buffer = new SpindleMeshBuffer();
        buffer.AppendCylinder(rawWaveform, rawPositions, slantDirection, appConfig, Vector3.zero, 1f);
        return buffer.ToMesh("WaveformCylinderMesh");
    }

    public static Vector3 CalculateISSDirection(Footprint dataPoint)
    {
        // testing purposes only
        float slantAmplification = 1f;

        // raw direction vector in geographic coordinates
        float lonDiff = dataPoint.instrumentLon - dataPoint.longitude;
        float latDiff = dataPoint.instrumentLat - dataPoint.latitude;
        float elevDiff = dataPoint.instrumentAlt - dataPoint.elevation;

        // conv to meters
        float latInMeters = latDiff * 111000f;
        float cosLat = Mathf.Cos(dataPoint.latitude * Mathf.Deg2Rad);
        float lonInMeters = lonDiff * 111000f * cosLat;
        Vector3 rawDirection = new Vector3(lonInMeters, elevDiff, latInMeters);

        // extract horizontal and vertical
        float horizontalMagnitude = Mathf.Sqrt(rawDirection.x * rawDirection.x + rawDirection.z * rawDirection.z);
        float verticalComponent = rawDirection.y;

        // exaggerate horizontal by testing slant amp for testing
        float amplifiedHorizontal = horizontalMagnitude * slantAmplification;
        float directionRatio = amplifiedHorizontal / horizontalMagnitude;
        Vector3 amplifiedDirection = new Vector3(
            rawDirection.x * directionRatio,
            verticalComponent,
            rawDirection.z * directionRatio
        ).normalized;

        // elevation * 0.01, but not sure if correct
        return new Vector3(amplifiedDirection.x, amplifiedDirection.y * 0.01f, amplifiedDirection.z);
    }



}

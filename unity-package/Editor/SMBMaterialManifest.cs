#if UNITY_EDITOR
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;

namespace StellarMeshBridge.Editor
{
    public sealed class SMBMaterialSpec
    {
        public string Name = "";
        public float R = 1f, G = 1f, B = 1f, Alpha = 1f;
        public float Metallic = 0f;
        public float Roughness = 0.5f;
        public float NormalScale = 1f;
        public float OcclusionStrength = 1f;
        public float CoatWeight = 0f;
        public float CoatRoughness = 0.03f;
        public float TransmissionWeight = 0f;
        public float Ior = 1.5f;
        public float UvScaleX = 1f, UvScaleY = 1f;
        public float UvOffsetX = 0f, UvOffsetY = 0f;
        public float EmR = 0f, EmG = 0f, EmB = 0f, EmStrength = 0f;
        public bool IsTransparent;
        public bool IsAlphaClip;
        public float AlphaCutoff = 0.5f;
        public bool DoubleSided;
        public bool UsesVertexColor;

        public string BaseTex = "";
        public string NormalTex = "";
        public string MetallicSmoothTex = "";
        public string OcclusionTex = "";
        public string EmissiveTex = "";

        public bool IsVfxLike()
        {
            if (!IsTransparent)
                return false;
            return EmStrength >= 0.5f &&
                   (EmR > 0.001f || EmG > 0.001f || EmB > 0.001f || !string.IsNullOrEmpty(EmissiveTex));
        }
    }

    /// <summary>
    /// Zero-dependency JSON parser for `*_materials.json` (and bridge JSON payloads)
    /// so the UPM package never requires Newtonsoft.Json across Unity 2022.3 & Unity 6.
    /// </summary>
    public static class SMBMiniJson
    {
        public static object Parse(string json)
        {
            if (string.IsNullOrEmpty(json))
                return null;
            int idx = 0;
            return ParseValue(json, ref idx);
        }

        private static void SkipWs(string s, ref int i)
        {
            while (i < s.Length && char.IsWhiteSpace(s[i]))
                i++;
        }

        private static object ParseValue(string s, ref int i)
        {
            SkipWs(s, ref i);
            if (i >= s.Length)
                return null;
            char c = s[i];
            if (c == '{') return ParseObject(s, ref i);
            if (c == '[') return ParseArray(s, ref i);
            if (c == '"') return ParseString(s, ref i);
            if (c == 't' && i + 4 <= s.Length && s.Substring(i, 4) == "true") { i += 4; return true; }
            if (c == 'f' && i + 5 <= s.Length && s.Substring(i, 5) == "false") { i += 5; return false; }
            if (c == 'n' && i + 4 <= s.Length && s.Substring(i, 4) == "null") { i += 4; return null; }
            return ParseNumber(s, ref i);
        }

        private static Dictionary<string, object> ParseObject(string s, ref int i)
        {
            var dict = new Dictionary<string, object>(StringComparer.Ordinal);
            i++; // '{'
            while (i < s.Length)
            {
                SkipWs(s, ref i);
                if (i < s.Length && s[i] == '}') { i++; break; }
                string key = ParseString(s, ref i);
                SkipWs(s, ref i);
                if (i < s.Length && s[i] == ':') i++;
                object val = ParseValue(s, ref i);
                if (key != null) dict[key] = val;
                SkipWs(s, ref i);
                if (i < s.Length && s[i] == ',') { i++; continue; }
                if (i < s.Length && s[i] == '}') { i++; break; }
                break;
            }
            return dict;
        }

        private static List<object> ParseArray(string s, ref int i)
        {
            var list = new List<object>();
            i++; // '['
            while (i < s.Length)
            {
                SkipWs(s, ref i);
                if (i < s.Length && s[i] == ']') { i++; break; }
                list.Add(ParseValue(s, ref i));
                SkipWs(s, ref i);
                if (i < s.Length && s[i] == ',') { i++; continue; }
                if (i < s.Length && s[i] == ']') { i++; break; }
                break;
            }
            return list;
        }

        private static string ParseString(string s, ref int i)
        {
            if (i >= s.Length || s[i] != '"')
                return "";
            i++; // '"'
            var sb = new StringBuilder();
            while (i < s.Length)
            {
                char c = s[i++];
                if (c == '"') break;
                if (c == '\\' && i < s.Length)
                {
                    char esc = s[i++];
                    switch (esc)
                    {
                        case '"': sb.Append('"'); break;
                        case '\\': sb.Append('\\'); break;
                        case '/': sb.Append('/'); break;
                        case 'b': sb.Append('\b'); break;
                        case 'f': sb.Append('\f'); break;
                        case 'n': sb.Append('\n'); break;
                        case 'r': sb.Append('\r'); break;
                        case 't': sb.Append('\t'); break;
                        case 'u':
                            if (i + 4 <= s.Length)
                            {
                                string hex = s.Substring(i, 4);
                                i += 4;
                                if (int.TryParse(hex, NumberStyles.HexNumber, CultureInfo.InvariantCulture, out int code))
                                    sb.Append((char)code);
                            }
                            break;
                        default:
                            sb.Append(esc);
                            break;
                    }
                }
                else
                {
                    sb.Append(c);
                }
            }
            return sb.ToString();
        }

        private static double ParseNumber(string s, ref int i)
        {
            int start = i;
            while (i < s.Length)
            {
                char c = s[i];
                if ((c >= '0' && c <= '9') || c == '-' || c == '+' || c == '.' || c == 'e' || c == 'E')
                    i++;
                else
                    break;
            }
            string numStr = s.Substring(start, i - start);
            return double.TryParse(numStr, NumberStyles.Float, CultureInfo.InvariantCulture, out double v) ? v : 0.0;
        }

        public static string Escape(string s)
        {
            if (s == null) return "null";
            var sb = new StringBuilder(s.Length + 2);
            sb.Append('"');
            foreach (char c in s)
            {
                switch (c)
                {
                    case '"': sb.Append("\\\""); break;
                    case '\\': sb.Append("\\\\"); break;
                    case '\b': sb.Append("\\b"); break;
                    case '\f': sb.Append("\\f"); break;
                    case '\n': sb.Append("\\n"); break;
                    case '\r': sb.Append("\\r"); break;
                    case '\t': sb.Append("\\t"); break;
                    default:
                        if (c < 32)
                            sb.Append("\\u").Append(((int)c).ToString("x4"));
                        else
                            sb.Append(c);
                        break;
                }
            }
            sb.Append('"');
            return sb.ToString();
        }
    }

    public static class SMBMaterialManifestLoader
    {
        public static List<SMBMaterialSpec> LoadFromFile(string manifestPath)
        {
            var specs = new List<SMBMaterialSpec>();
            if (string.IsNullOrEmpty(manifestPath) || !File.Exists(manifestPath))
                return specs;

            string json = File.ReadAllText(manifestPath, Encoding.UTF8);
            var arr = SMBMiniJson.Parse(json) as List<object>;
            if (arr == null)
                return specs;

            foreach (object item in arr)
            {
                var d = item as Dictionary<string, object>;
                if (d == null)
                    continue;
                string name = GetString(d, "name", "").Trim();
                if (string.IsNullOrEmpty(name))
                    continue;

                var spec = new SMBMaterialSpec { Name = name };
                var pbr = GetDict(d, "pbr");
                var tex = GetDict(d, "textures");

                var bc = GetFloatList(pbr, "Base Color");
                if (bc != null && bc.Count >= 3)
                {
                    spec.R = bc[0];
                    spec.G = bc[1];
                    spec.B = bc[2];
                }

                spec.Alpha = GetFloat(pbr, "Alpha", 1f);
                spec.Metallic = GetFloat(pbr, "Metallic", 0f);
                spec.Roughness = GetFloat(pbr, "Roughness", 0.5f);
                spec.OcclusionStrength = GetFloat(pbr, "Occlusion Strength", 1f);
                spec.CoatWeight = GetFloat(pbr, "Coat Weight", 0f);
                spec.CoatRoughness = GetFloat(pbr, "Coat Roughness", 0.03f);
                spec.TransmissionWeight = GetFloat(pbr, "Transmission Weight", 0f);
                spec.Ior = GetFloat(pbr, "IOR", 1.5f);

                var ec = GetFloatList(pbr, "Emission Color");
                if (ec != null && ec.Count >= 3)
                {
                    spec.EmR = ec[0];
                    spec.EmG = ec[1];
                    spec.EmB = ec[2];
                }
                spec.EmStrength = GetFloat(pbr, "Emission Strength", 0f);

                spec.NormalScale = GetFloat(d, "normal_scale", 1f);
                var uvScale = GetFloatList(d, "uv_scale");
                if (uvScale != null && uvScale.Count >= 2)
                {
                    spec.UvScaleX = uvScale[0];
                    spec.UvScaleY = uvScale[1];
                }
                var uvOffset = GetFloatList(d, "uv_offset");
                if (uvOffset != null && uvOffset.Count >= 2)
                {
                    spec.UvOffsetX = uvOffset[0];
                    spec.UvOffsetY = uvOffset[1];
                }

                spec.IsTransparent = GetBool(d, "is_transparent", false);
                spec.IsAlphaClip = GetBool(d, "is_alpha_clip", false);
                spec.AlphaCutoff = GetFloat(d, "alpha_threshold", 0.5f);
                spec.DoubleSided = GetBool(d, "double_sided", false);
                spec.UsesVertexColor = GetBool(d, "uses_vertex_color", false);

                spec.BaseTex = GetFirstString(tex, "Base Color");
                spec.NormalTex = GetFirstString(tex, "Normal");
                spec.EmissiveTex = GetFirstString(tex, "Emission Color");
                spec.MetallicSmoothTex = GetFirstString(tex, "Unity_MetallicSmoothness");
                spec.OcclusionTex = GetFirstString(tex, "Occlusion");

                specs.Add(spec);
            }

            return specs;
        }

        private static Dictionary<string, object> GetDict(Dictionary<string, object> d, string key)
        {
            if (d != null && d.TryGetValue(key, out object v))
                return v as Dictionary<string, object>;
            return null;
        }

        private static string GetString(Dictionary<string, object> d, string key, string defVal)
        {
            if (d != null && d.TryGetValue(key, out object v) && v is string s)
                return s;
            return defVal;
        }

        private static string GetFirstString(Dictionary<string, object> d, string key)
        {
            if (d != null && d.TryGetValue(key, out object v) && v is List<object> list && list.Count > 0 && list[0] is string s)
                return s;
            return "";
        }

        private static bool GetBool(Dictionary<string, object> d, string key, bool defVal)
        {
            if (d != null && d.TryGetValue(key, out object v) && v is bool b)
                return b;
            return defVal;
        }

        private static float GetFloat(Dictionary<string, object> d, string key, float defVal)
        {
            if (d != null && d.TryGetValue(key, out object v))
            {
                if (v is double dv) return (float)dv;
                if (v is float fv) return fv;
                if (v is int iv) return iv;
            }
            return defVal;
        }

        private static List<float> GetFloatList(Dictionary<string, object> d, string key)
        {
            if (d != null && d.TryGetValue(key, out object v) && v is List<object> arr)
            {
                var res = new List<float>(arr.Count);
                foreach (object o in arr)
                {
                    if (o is double dv) res.Add((float)dv);
                    else if (o is float fv) res.Add(fv);
                    else if (o is int iv) res.Add(iv);
                }
                return res;
            }
            return null;
        }
    }
}
#endif

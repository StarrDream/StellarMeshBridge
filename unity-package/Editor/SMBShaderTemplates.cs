#if UNITY_EDITOR
using System;
using System.IO;
using System.Text;
using UnityEditor;
using UnityEngine;

namespace StellarMeshBridge.Editor
{
    /// <summary>
    /// Pipeline-aware shader templates materialized on demand into
    /// `Assets/StellarMeshBridge/GeneratedShaders/` ONLY for the active Render Pipeline
    /// (URP 14/17, HDRP 14/17, or Built-in RP across Unity 2022.3 LTS and Unity 6).
    /// This guarantees zero shader compile errors when installing the UPM package into
    /// any render pipeline.
    /// </summary>
    public static class SMBShaderTemplates
    {
        public static Shader EnsureShader(SMBPipelineKind pipeline, bool isVfx)
        {
            string fileName;
            string shaderName;
            string source;

            if (isVfx)
            {
                switch (pipeline)
                {
                    case SMBPipelineKind.URP:
                        fileName = "SMB_URP_TransparentEmissiveVFX.shader";
                        shaderName = "StellarMeshBridge/URP/TransparentEmissiveVFX";
                        source = UrpTransparentEmissiveVfx;
                        break;
                    case SMBPipelineKind.HDRP:
                        fileName = "SMB_HDRP_TransparentEmissiveVFX.shader";
                        shaderName = "StellarMeshBridge/HDRP/TransparentEmissiveVFX";
                        source = HdrpTransparentEmissiveVfx;
                        break;
                    default:
                        fileName = "SMB_BuiltIn_TransparentEmissiveVFX.shader";
                        shaderName = "StellarMeshBridge/BuiltIn/TransparentEmissiveVFX";
                        source = BuiltInTransparentEmissiveVfx;
                        break;
                }
            }
            else
            {
                switch (pipeline)
                {
                    case SMBPipelineKind.URP:
                        fileName = "SMB_URP_LitVertexColor.shader";
                        shaderName = "StellarMeshBridge/URP/LitVertexColor";
                        source = UrpLitVertexColor;
                        break;
                    case SMBPipelineKind.HDRP:
                        // HDRP uses native HDRP/Lit (full MaskMap, Clearcoat, Refraction/Transmission)
                        return Shader.Find("HDRP/Lit");
                    default:
                        fileName = "SMB_BuiltIn_LitVertexColor.shader";
                        shaderName = "StellarMeshBridge/BuiltIn/LitVertexColor";
                        source = BuiltInLitVertexColor;
                        break;
                }
            }

            if (!Directory.Exists(SMBSettings.ShadersFolder))
                Directory.CreateDirectory(SMBSettings.ShadersFolder);

            string shaderPath = SMBSettings.ShadersFolder + "/" + fileName;
            bool needWrite = !File.Exists(shaderPath);
            if (!needWrite)
            {
                try
                {
                    string existing = File.ReadAllText(shaderPath, Encoding.UTF8);
                    if (!string.Equals(existing, source, StringComparison.Ordinal))
                        needWrite = true;
                }
                catch (Exception)
                {
                    needWrite = true;
                }
            }

            if (needWrite)
            {
                File.WriteAllText(shaderPath, source, new UTF8Encoding(false));
                AssetDatabase.ImportAsset(shaderPath, ImportAssetOptions.ForceSynchronousImport);
            }

            Shader s = AssetDatabase.LoadAssetAtPath<Shader>(shaderPath);
            return s != null ? s : Shader.Find(shaderName);
        }

        public const string UrpLitVertexColor = @"Shader ""StellarMeshBridge/URP/LitVertexColor""
{
    Properties
    {
        [MainTexture] _BaseMap(""Albedo"", 2D) = ""white"" {}
        [MainColor] _BaseColor(""Color"", Color) = (1,1,1,1)
        _Cutoff(""Alpha Cutoff"", Range(0.0, 1.0)) = 0.5
        _Smoothness(""Smoothness"", Range(0.0, 1.0)) = 0.5
        _Metallic(""Metallic"", Range(0.0, 1.0)) = 0.0
        _MetallicGlossMap(""Metallic"", 2D) = ""white"" {}
        _SpecColor(""Specular"", Color) = (0.2, 0.2, 0.2)
        _BumpScale(""Scale"", Float) = 1.0
        _BumpMap(""Normal Map"", 2D) = ""bump"" {}
        _OcclusionStrength(""Strength"", Range(0.0, 1.0)) = 1.0
        _OcclusionMap(""Occlusion"", 2D) = ""white"" {}
        [HDR] _EmissionColor(""Color"", Color) = (0,0,0)
        _EmissionMap(""Emission"", 2D) = ""white"" {}
        _ClearCoatMask(""_ClearCoatMask"", Float) = 0.0
        _ClearCoatSmoothness(""_ClearCoatSmoothness"", Float) = 0.0

        _Surface(""__surface"", Float) = 0.0
        _Blend(""__blend"", Float) = 0.0
        _Cull(""__cull"", Float) = 2.0
        [ToggleUI] _AlphaClip(""__clip"", Float) = 0.0
        [HideInInspector] _SrcBlend(""__src"", Float) = 1.0
        [HideInInspector] _DstBlend(""__dst"", Float) = 0.0
        [HideInInspector] _SrcBlendAlpha(""__srcA"", Float) = 1.0
        [HideInInspector] _DstBlendAlpha(""__dstA"", Float) = 0.0
        [HideInInspector] _ZWrite(""__zw"", Float) = 1.0
        [HideInInspector] _SmoothnessTextureChannel(""__channel"", Float) = 0.0
        [HideInInspector] _MainTex(""BaseMap"", 2D) = ""white"" {}
        [HideInInspector] _Color(""Base Color"", Color) = (1,1,1,1)
    }

    SubShader
    {
        Tags
        {
            ""RenderType"" = ""Opaque""
            ""RenderPipeline"" = ""UniversalPipeline""
            ""UniversalMaterialType"" = ""Lit""
            ""IgnoreProjector"" = ""True""
        }
        LOD 300

        Pass
        {
            Name ""ForwardLit""
            Tags { ""LightMode"" = ""UniversalForward"" }

            Blend [_SrcBlend] [_DstBlend], [_SrcBlendAlpha] [_DstBlendAlpha]
            ZWrite [_ZWrite]
            Cull [_Cull]

            HLSLPROGRAM
            #pragma target 3.0
            #pragma vertex SMBVert
            #pragma fragment SMBFrag

            #pragma shader_feature_local _NORMALMAP
            #pragma shader_feature_local_fragment _SURFACE_TYPE_TRANSPARENT
            #pragma shader_feature_local_fragment _ALPHATEST_ON
            #pragma shader_feature_local_fragment _EMISSION
            #pragma shader_feature_local_fragment _METALLICSPECGLOSSMAP
            #pragma shader_feature_local_fragment _OCCLUSIONMAP
            #pragma shader_feature_local_fragment _CLEARCOAT
            #pragma shader_feature_local_fragment _SPECULARHIGHLIGHTS_OFF
            #pragma shader_feature_local_fragment _ENVIRONMENTREFLECTIONS_OFF
            #pragma shader_feature_local _RECEIVE_SHADOWS_OFF

            #pragma multi_compile _ _MAIN_LIGHT_SHADOWS _MAIN_LIGHT_SHADOWS_CASCADE _MAIN_LIGHT_SHADOWS_SCREEN
            #pragma multi_compile _ _ADDITIONAL_LIGHTS_VERTEX _ADDITIONAL_LIGHTS
            #pragma multi_compile_fragment _ _ADDITIONAL_LIGHT_SHADOWS
            #pragma multi_compile_fragment _ _SHADOWS_SOFT
            #pragma multi_compile_fragment _ _SCREEN_SPACE_OCCLUSION
            #pragma multi_compile _ LIGHTMAP_ON
            #pragma multi_compile_fog
            #pragma multi_compile_instancing

            #include ""Packages/com.unity.render-pipelines.universal/Shaders/LitInput.hlsl""
            #include ""Packages/com.unity.render-pipelines.universal/ShaderLibrary/Lighting.hlsl""

            struct SMBAttributes
            {
                float4 positionOS       : POSITION;
                float3 normalOS         : NORMAL;
                float4 tangentOS        : TANGENT;
                float2 texcoord         : TEXCOORD0;
                float2 staticLightmapUV : TEXCOORD1;
                half4  color            : COLOR;
                UNITY_VERTEX_INPUT_INSTANCE_ID
            };

            struct SMBVaryings
            {
                float2 uv           : TEXCOORD0;
                float3 positionWS   : TEXCOORD1;
                float3 normalWS     : TEXCOORD2;
                half4  tangentWS    : TEXCOORD3;
                half   fogFactor    : TEXCOORD4;
                float4 shadowCoord  : TEXCOORD5;
                half4  color        : TEXCOORD6;
                DECLARE_LIGHTMAP_OR_SH(staticLightmapUV, vertexSH, 7);
                float4 positionCS   : SV_POSITION;
                UNITY_VERTEX_INPUT_INSTANCE_ID
                UNITY_VERTEX_OUTPUT_STEREO
            };

            SMBVaryings SMBVert(SMBAttributes input)
            {
                SMBVaryings output = (SMBVaryings)0;
                UNITY_SETUP_INSTANCE_ID(input);
                UNITY_TRANSFER_INSTANCE_ID(input, output);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(output);

                VertexPositionInputs posInputs = GetVertexPositionInputs(input.positionOS.xyz);
                VertexNormalInputs nrmInputs = GetVertexNormalInputs(input.normalOS, input.tangentOS);

                output.uv = TRANSFORM_TEX(input.texcoord, _BaseMap);
                output.positionWS = posInputs.positionWS;
                output.positionCS = posInputs.positionCS;
                output.normalWS = nrmInputs.normalWS;
                real sign = input.tangentOS.w * GetOddNegativeScale();
                output.tangentWS = half4(nrmInputs.tangentWS.xyz, sign);
                output.fogFactor = ComputeFogFactor(posInputs.positionCS.z);
                output.shadowCoord = GetShadowCoord(posInputs);
                output.color = input.color;

                OUTPUT_LIGHTMAP_UV(input.staticLightmapUV, unity_LightmapST, output.staticLightmapUV);
                OUTPUT_SH(output.normalWS.xyz, output.vertexSH);
                return output;
            }

            half4 SMBFrag(SMBVaryings input) : SV_Target
            {
                UNITY_SETUP_INSTANCE_ID(input);
                UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(input);

                SurfaceData surfaceData;
                InitializeStandardLitSurfaceData(input.uv, surfaceData);

                #if defined(UNITY_COLORSPACE_GAMMA)
                    half3 vc = input.color.rgb;
                #else
                    half3 vc = SRGBToLinear(input.color.rgb);
                #endif
                surfaceData.albedo *= vc;

                InputData inputData = (InputData)0;
                inputData.positionWS = input.positionWS;
                #if defined(_NORMALMAP)
                    float sgn = input.tangentWS.w;
                    float3 bitangent = sgn * cross(input.normalWS.xyz, input.tangentWS.xyz);
                    half3x3 tangentToWorld = half3x3(input.tangentWS.xyz, bitangent.xyz, input.normalWS.xyz);
                    inputData.tangentToWorld = tangentToWorld;
                    inputData.normalWS = TransformTangentToWorld(surfaceData.normalTS, tangentToWorld);
                #else
                    inputData.normalWS = input.normalWS;
                #endif
                inputData.normalWS = NormalizeNormalPerPixel(inputData.normalWS);
                inputData.viewDirectionWS = GetWorldSpaceNormalizeViewDir(input.positionWS);
                #if defined(REQUIRES_VERTEX_SHADOW_COORD_INTERPOLATOR)
                    inputData.shadowCoord = input.shadowCoord;
                #elif defined(MAIN_LIGHT_CALCULATE_SHADOWS)
                    inputData.shadowCoord = TransformWorldToShadowCoord(input.positionWS);
                #else
                    inputData.shadowCoord = float4(0, 0, 0, 0);
                #endif
                inputData.fogCoord = InitializeInputDataFog(float4(input.positionWS, 1.0), input.fogFactor);
                inputData.bakedGI = SAMPLE_GI(input.staticLightmapUV, input.vertexSH, inputData.normalWS);
                inputData.normalizedScreenSpaceUV = GetNormalizedScreenSpaceUV(input.positionCS);
                inputData.shadowMask = SAMPLE_SHADOWMASK(input.staticLightmapUV);

                half4 color = UniversalFragmentPBR(inputData, surfaceData);
                color.rgb = MixFog(color.rgb, inputData.fogCoord);
                #if defined(_SURFACE_TYPE_TRANSPARENT)
                    color.a = color.a;
                #else
                    color.a = 1.0h;
                #endif
                return color;
            }
            ENDHLSL
        }

        Pass
        {
            Name ""ShadowCaster""
            Tags { ""LightMode"" = ""ShadowCaster"" }

            ZWrite On
            ZTest LEqual
            ColorMask 0
            Cull [_Cull]

            HLSLPROGRAM
            #pragma target 3.0
            #pragma vertex ShadowPassVertex
            #pragma fragment ShadowPassFragment
            #pragma shader_feature_local_fragment _ALPHATEST_ON
            #pragma multi_compile_instancing
            #pragma multi_compile_vertex _ _CASTING_PUNCTUAL_LIGHT_SHADOW

            #include ""Packages/com.unity.render-pipelines.universal/Shaders/LitInput.hlsl""
            #include ""Packages/com.unity.render-pipelines.universal/Shaders/ShadowCasterPass.hlsl""
            ENDHLSL
        }

        Pass
        {
            Name ""DepthOnly""
            Tags { ""LightMode"" = ""DepthOnly"" }

            ZWrite On
            ColorMask R
            Cull [_Cull]

            HLSLPROGRAM
            #pragma target 3.0
            #pragma vertex DepthOnlyVertex
            #pragma fragment DepthOnlyFragment
            #pragma shader_feature_local_fragment _ALPHATEST_ON
            #pragma multi_compile_instancing

            #include ""Packages/com.unity.render-pipelines.universal/Shaders/LitInput.hlsl""
            #include ""Packages/com.unity.render-pipelines.universal/Shaders/DepthOnlyPass.hlsl""
            ENDHLSL
        }

        Pass
        {
            Name ""DepthNormals""
            Tags { ""LightMode"" = ""DepthNormals"" }

            ZWrite On
            Cull [_Cull]

            HLSLPROGRAM
            #pragma target 3.0
            #pragma vertex DepthNormalsVertex
            #pragma fragment DepthNormalsFragment
            #pragma shader_feature_local _NORMALMAP
            #pragma shader_feature_local_fragment _ALPHATEST_ON
            #pragma multi_compile_instancing

            #include ""Packages/com.unity.render-pipelines.universal/Shaders/LitInput.hlsl""
            #include ""Packages/com.unity.render-pipelines.universal/Shaders/DepthNormalsPass.hlsl""
            ENDHLSL
        }
    }

    FallBack ""Universal Render Pipeline/Lit""
}
";

        public const string UrpTransparentEmissiveVfx = @"Shader ""StellarMeshBridge/URP/TransparentEmissiveVFX""
{
    Properties
    {
        [MainTexture] _BaseMap(""Base Map"", 2D) = ""white"" {}
        [MainColor] _BaseColor(""Base Color"", Color) = (1,1,1,1)
        _EmissionMap(""Emission Map"", 2D) = ""white"" {}
        [HDR] _EmissionColor(""Emission Color"", Color) = (1,1,1,1)
        _Cull(""Cull"", Float) = 0.0
        _SrcBlend(""SrcBlend"", Float) = 5.0
        _DstBlend(""DstBlend"", Float) = 10.0
    }

    SubShader
    {
        Tags
        {
            ""RenderType"" = ""Transparent""
            ""Queue"" = ""Transparent""
            ""RenderPipeline"" = ""UniversalPipeline""
            ""IgnoreProjector"" = ""True""
        }

        Pass
        {
            Name ""VFXUnlit""
            Tags { ""LightMode"" = ""UniversalForward"" }

            Blend [_SrcBlend] [_DstBlend]
            ZWrite Off
            Cull [_Cull]

            HLSLPROGRAM
            #pragma target 2.0
            #pragma vertex VFXVert
            #pragma fragment VFXFrag
            #pragma shader_feature_local_fragment _EMISSION
            #pragma shader_feature_local_fragment _USE_VERTEX_COLOR
            #pragma multi_compile_fog
            #pragma multi_compile_instancing

            #include ""Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl""

            CBUFFER_START(UnityPerMaterial)
                float4 _BaseMap_ST;
                half4 _BaseColor;
                half4 _EmissionColor;
            CBUFFER_END

            TEXTURE2D(_BaseMap);        SAMPLER(sampler_BaseMap);
            TEXTURE2D(_EmissionMap);    SAMPLER(sampler_EmissionMap);

            struct Attributes
            {
                float4 positionOS : POSITION;
                float2 uv         : TEXCOORD0;
                half4  color      : COLOR;
                UNITY_VERTEX_INPUT_INSTANCE_ID
            };

            struct Varyings
            {
                float2 uv         : TEXCOORD0;
                half   fogFactor  : TEXCOORD1;
                half4  color      : TEXCOORD2;
                float4 positionCS : SV_POSITION;
                UNITY_VERTEX_INPUT_INSTANCE_ID
                UNITY_VERTEX_OUTPUT_STEREO
            };

            Varyings VFXVert(Attributes input)
            {
                Varyings output = (Varyings)0;
                UNITY_SETUP_INSTANCE_ID(input);
                UNITY_TRANSFER_INSTANCE_ID(input, output);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(output);

                VertexPositionInputs posInputs = GetVertexPositionInputs(input.positionOS.xyz);
                output.positionCS = posInputs.positionCS;
                output.uv = TRANSFORM_TEX(input.uv, _BaseMap);
                output.fogFactor = ComputeFogFactor(posInputs.positionCS.z);
                output.color = input.color;
                return output;
            }

            half4 VFXFrag(Varyings input) : SV_Target
            {
                UNITY_SETUP_INSTANCE_ID(input);
                UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(input);

                half4 baseSample = SAMPLE_TEXTURE2D(_BaseMap, sampler_BaseMap, input.uv) * _BaseColor;
                #if defined(_USE_VERTEX_COLOR)
                    #if defined(UNITY_COLORSPACE_GAMMA)
                        baseSample.rgb *= input.color.rgb;
                    #else
                        baseSample.rgb *= SRGBToLinear(input.color.rgb);
                    #endif
                    baseSample.a *= input.color.a;
                #endif
                half alpha = saturate(baseSample.a);

                #if defined(_EMISSION)
                    half3 emSample = SAMPLE_TEXTURE2D(_EmissionMap, sampler_EmissionMap, input.uv).rgb * _EmissionColor.rgb;
                    half3 rgb = baseSample.rgb * 0.15h + emSample;
                #else
                    half3 rgb = baseSample.rgb;
                #endif

                half peak = max(rgb.r, max(rgb.g, rgb.b));
                if (peak > 1.0h)
                {
                    half targetPeak = 1.0h + 0.45h * (1.0h - exp(-(peak - 1.0h) * 0.7h));
                    rgb *= (targetPeak / peak);
                }

                rgb = MixFog(rgb, input.fogFactor);
                return half4(rgb, alpha);
            }
            ENDHLSL
        }
    }
}
";

        public const string BuiltInLitVertexColor = @"Shader ""StellarMeshBridge/BuiltIn/LitVertexColor""
{
    Properties
    {
        _Color(""Color"", Color) = (1,1,1,1)
        _MainTex(""Albedo (RGB)"", 2D) = ""white"" {}
        _Cutoff(""Alpha Cutoff"", Range(0.0, 1.0)) = 0.5
        _Glossiness(""Smoothness"", Range(0.0, 1.0)) = 0.5
        _GlossMapScale(""Smoothness Scale"", Range(0.0, 1.0)) = 1.0
        _Metallic(""Metallic"", Range(0.0, 1.0)) = 0.0
        _MetallicGlossMap(""Metallic"", 2D) = ""white"" {}
        _BumpScale(""Scale"", Float) = 1.0
        _BumpMap(""Normal Map"", 2D) = ""bump"" {}
        _OcclusionStrength(""Strength"", Range(0.0, 1.0)) = 1.0
        _OcclusionMap(""Occlusion"", 2D) = ""white"" {}
        [HDR] _EmissionColor(""Color"", Color) = (0,0,0)
        _EmissionMap(""Emission"", 2D) = ""white"" {}
        _Cull(""Cull"", Float) = 2.0
    }

    SubShader
    {
        Tags { ""RenderType"" = ""Opaque"" }
        LOD 200
        Cull [_Cull]

        CGPROGRAM
        #pragma surface surf Standard fullforwardshadows addshadow
        #pragma target 3.0
        #pragma shader_feature_local _NORMALMAP
        #pragma shader_feature_local _METALLICGLOSSMAP
        #pragma shader_feature_local _EMISSION
        #pragma shader_feature_local _ALPHATEST_ON

        #include ""UnityCG.cginc""

        sampler2D _MainTex;
        sampler2D _MetallicGlossMap;
        sampler2D _BumpMap;
        sampler2D _OcclusionMap;
        sampler2D _EmissionMap;

        fixed4 _Color;
        half _Cutoff;
        half _Glossiness;
        half _GlossMapScale;
        half _Metallic;
        half _BumpScale;
        half _OcclusionStrength;
        half4 _EmissionColor;

        struct Input
        {
            float2 uv_MainTex;
            float4 color : COLOR;
        };

        void surf(Input IN, inout SurfaceOutputStandard o)
        {
            fixed4 c = tex2D(_MainTex, IN.uv_MainTex) * _Color;
            #ifdef _ALPHATEST_ON
                clip(c.a - _Cutoff);
            #endif
            half3 vc = IsGammaSpace() ? IN.color.rgb : GammaToLinearSpace(IN.color.rgb);
            o.Albedo = c.rgb * vc;
            o.Alpha = c.a;

            #ifdef _METALLICGLOSSMAP
                fixed4 ms = tex2D(_MetallicGlossMap, IN.uv_MainTex);
                o.Metallic = ms.r * _Metallic;
                o.Smoothness = ms.a * _GlossMapScale;
            #else
                o.Metallic = _Metallic;
                o.Smoothness = _Glossiness;
            #endif

            #ifdef _NORMALMAP
                o.Normal = UnpackScaleNormal(tex2D(_BumpMap, IN.uv_MainTex), _BumpScale);
            #endif

            half occ = tex2D(_OcclusionMap, IN.uv_MainTex).g;
            o.Occlusion = lerp(1.0h, occ, _OcclusionStrength);

            #ifdef _EMISSION
                o.Emission = tex2D(_EmissionMap, IN.uv_MainTex).rgb * _EmissionColor.rgb;
            #endif
        }
        ENDCG
    }
    FallBack ""Standard""
}
";

        public const string BuiltInTransparentEmissiveVfx = @"Shader ""StellarMeshBridge/BuiltIn/TransparentEmissiveVFX""
{
    Properties
    {
        _MainTex(""Base Map"", 2D) = ""white"" {}
        _Color(""Base Color"", Color) = (1,1,1,1)
        _EmissionMap(""Emission Map"", 2D) = ""white"" {}
        [HDR] _EmissionColor(""Emission Color"", Color) = (1,1,1,1)
        _Cull(""Cull"", Float) = 0.0
        _SrcBlend(""SrcBlend"", Float) = 5.0
        _DstBlend(""DstBlend"", Float) = 10.0
    }

    SubShader
    {
        Tags
        {
            ""RenderType"" = ""Transparent""
            ""Queue"" = ""Transparent""
            ""IgnoreProjector"" = ""True""
        }

        Pass
        {
            Blend [_SrcBlend] [_DstBlend]
            ZWrite Off
            Cull [_Cull]

            CGPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #pragma shader_feature_local _EMISSION
            #pragma shader_feature_local _USE_VERTEX_COLOR
            #pragma multi_compile_fog
            #include ""UnityCG.cginc""

            sampler2D _MainTex;
            float4 _MainTex_ST;
            fixed4 _Color;
            sampler2D _EmissionMap;
            half4 _EmissionColor;

            struct appdata
            {
                float4 vertex : POSITION;
                float2 uv     : TEXCOORD0;
                fixed4 color  : COLOR;
            };

            struct v2f
            {
                float2 uv     : TEXCOORD0;
                UNITY_FOG_COORDS(1)
                fixed4 color  : TEXCOORD2;
                float4 vertex : SV_POSITION;
            };

            v2f vert(appdata v)
            {
                v2f o;
                o.vertex = UnityObjectToClipPos(v.vertex);
                o.uv = TRANSFORM_TEX(v.uv, _MainTex);
                o.color = v.color;
                UNITY_TRANSFER_FOG(o, o.vertex);
                return o;
            }

            half4 frag(v2f i) : SV_Target
            {
                half4 baseSample = tex2D(_MainTex, i.uv) * _Color;
                #ifdef _USE_VERTEX_COLOR
                    half3 vc = IsGammaSpace() ? i.color.rgb : GammaToLinearSpace(i.color.rgb);
                    baseSample.rgb *= vc;
                    baseSample.a *= i.color.a;
                #endif
                half alpha = saturate(baseSample.a);
                #ifdef _EMISSION
                    half3 emSample = tex2D(_EmissionMap, i.uv).rgb * _EmissionColor.rgb;
                    half3 rgb = baseSample.rgb * 0.15h + emSample;
                #else
                    half3 rgb = baseSample.rgb;
                #endif

                half peak = max(rgb.r, max(rgb.g, rgb.b));
                if (peak > 1.0h)
                {
                    half targetPeak = 1.0h + 0.45h * (1.0h - exp(-(peak - 1.0h) * 0.7h));
                    rgb *= (targetPeak / peak);
                }

                UNITY_APPLY_FOG(i.fogCoord, rgb);
                return half4(rgb, alpha);
            }
            ENDCG
        }
    }
}
";

        public const string HdrpTransparentEmissiveVfx = @"Shader ""StellarMeshBridge/HDRP/TransparentEmissiveVFX""
{
    Properties
    {
        [MainTexture] _BaseColorMap(""Base Map"", 2D) = ""white"" {}
        [MainColor] _BaseColor(""Base Color"", Color) = (1,1,1,1)
        _EmissiveColorMap(""Emission Map"", 2D) = ""white"" {}
        [HDR] _EmissiveColor(""Emission Color"", Color) = (1,1,1,1)
        _Cull(""Cull"", Float) = 0.0
        _SrcBlend(""SrcBlend"", Float) = 5.0
        _DstBlend(""DstBlend"", Float) = 10.0
    }

    SubShader
    {
        Tags
        {
            ""RenderType"" = ""Transparent""
            ""Queue"" = ""Transparent""
            ""RenderPipeline"" = ""HDRenderPipeline""
            ""IgnoreProjector"" = ""True""
        }

        Pass
        {
            Name ""ForwardOnly""
            Tags { ""LightMode"" = ""ForwardOnly"" }

            Blend [_SrcBlend] [_DstBlend]
            ZWrite Off
            Cull [_Cull]

            HLSLPROGRAM
            #pragma target 4.5
            #pragma vertex VFXVert
            #pragma fragment VFXFrag
            #pragma shader_feature_local_fragment _EMISSION
            #pragma shader_feature_local_fragment _USE_VERTEX_COLOR
            #pragma multi_compile_instancing

            #include ""Packages/com.unity.render-pipelines.core/ShaderLibrary/Common.hlsl""
            #include ""Packages/com.unity.render-pipelines.high-definition/Runtime/ShaderLibrary/ShaderVariables.hlsl""

            CBUFFER_START(UnityPerMaterial)
                float4 _BaseColorMap_ST;
                float4 _BaseColor;
                float4 _EmissiveColor;
            CBUFFER_END

            TEXTURE2D(_BaseColorMap);      SAMPLER(sampler_BaseColorMap);
            TEXTURE2D(_EmissiveColorMap);  SAMPLER(sampler_EmissiveColorMap);

            struct Attributes
            {
                float3 positionOS : POSITION;
                float2 uv         : TEXCOORD0;
                float4 color      : COLOR;
                UNITY_VERTEX_INPUT_INSTANCE_ID
            };

            struct Varyings
            {
                float2 uv         : TEXCOORD0;
                float4 color      : TEXCOORD1;
                float4 positionCS : SV_POSITION;
                UNITY_VERTEX_INPUT_INSTANCE_ID
                UNITY_VERTEX_OUTPUT_STEREO
            };

            Varyings VFXVert(Attributes input)
            {
                Varyings output = (Varyings)0;
                UNITY_SETUP_INSTANCE_ID(input);
                UNITY_TRANSFER_INSTANCE_ID(input, output);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(output);

                output.positionCS = TransformObjectToHClip(input.positionOS);
                output.uv = input.uv * _BaseColorMap_ST.xy + _BaseColorMap_ST.zw;
                output.color = input.color;
                return output;
            }

            float4 VFXFrag(Varyings input) : SV_Target
            {
                UNITY_SETUP_INSTANCE_ID(input);
                UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(input);

                float4 baseSample = SAMPLE_TEXTURE2D(_BaseColorMap, sampler_BaseColorMap, input.uv) * _BaseColor;
                #if defined(_USE_VERTEX_COLOR)
                    baseSample.rgb *= SRGBToLinear(input.color.rgb);
                    baseSample.a *= input.color.a;
                #endif
                float alpha = saturate(baseSample.a);

                #if defined(_EMISSION)
                    float3 emSample = SAMPLE_TEXTURE2D(_EmissiveColorMap, sampler_EmissiveColorMap, input.uv).rgb * _EmissiveColor.rgb;
                    float3 rgb = baseSample.rgb * 0.15 + emSample;
                #else
                    float3 rgb = baseSample.rgb;
                #endif

                float peak = max(rgb.r, max(rgb.g, rgb.b));
                if (peak > 1.0)
                {
                    float targetPeak = 1.0 + 0.45 * (1.0 - exp(-(peak - 1.0) * 0.7));
                    rgb *= (targetPeak / peak);
                }

                return float4(rgb, alpha);
            }
            ENDHLSL
        }
    }
}
";
    }
}
#endif

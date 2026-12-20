<!DOCTYPE qgis PUBLIC 'http://mrcc.com/qgis.dtd' 'SYSTEM'>
<qgis version="3.34" styleCategories="Symbology">
 <pipe>
  <rasterrenderer type="singlebandpseudocolor" band="1" opacity="0.75" alphaBand="-1" classificationMin="-135.000001" classificationMax="-75.000001">
   <rastershader>
    <colorrampshader colorRampType="DISCRETE" classificationMode="1" clip="0" minimumValue="-135.000001" maximumValue="-75.000001">
      <item alpha="255" value="-125.000001" label="&lt; -125 dBm" color="#7b0000"/>
      <item alpha="255" value="-115.000001" label="-125 to -115" color="#d7191c"/>
      <item alpha="255" value="-105.000001" label="-115 to -105 (below target)" color="#fdae61"/>
      <item alpha="255" value="-95.000001" label="-105 to -95 (meets target)" color="#a6d96a"/>
      <item alpha="255" value="-85.000001" label="-95 to -85" color="#52b151"/>
      <item alpha="255" value="inf" label="&gt;= -85 dBm" color="#1a7837"/>
    </colorrampshader>
   </rastershader>
  </rasterrenderer>
 </pipe>
</qgis>

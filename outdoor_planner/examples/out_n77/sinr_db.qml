<!DOCTYPE qgis PUBLIC 'http://mrcc.com/qgis.dtd' 'SYSTEM'>
<qgis version="3.34" styleCategories="Symbology">
 <pipe>
  <rasterrenderer type="singlebandpseudocolor" band="1" opacity="0.75" alphaBand="-1" classificationMin="-20.000000999999997" classificationMax="19.999999000000003">
   <rastershader>
    <colorrampshader colorRampType="DISCRETE" classificationMode="1" clip="0" minimumValue="-20.000000999999997" maximumValue="19.999999000000003">
      <item alpha="255" value="-10.000001" label="&lt; -10 dB" color="#7b0000"/>
      <item alpha="255" value="-5.000001" label="-10 to -5" color="#d7191c"/>
      <item alpha="255" value="-1e-06" label="-5 to 0 (below target)" color="#fdae61"/>
      <item alpha="255" value="4.999999" label="0 to 5 (meets target)" color="#a6d96a"/>
      <item alpha="255" value="9.999999" label="5 to 10" color="#52b151"/>
      <item alpha="255" value="inf" label="&gt;= 10 dB" color="#1a7837"/>
    </colorrampshader>
   </rastershader>
  </rasterrenderer>
 </pipe>
</qgis>

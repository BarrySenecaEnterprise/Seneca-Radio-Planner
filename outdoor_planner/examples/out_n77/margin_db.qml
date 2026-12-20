<!DOCTYPE qgis PUBLIC 'http://mrcc.com/qgis.dtd' 'SYSTEM'>
<qgis version="3.34" styleCategories="Symbology">
 <pipe>
  <rasterrenderer type="singlebandpseudocolor" band="1" opacity="0.6" alphaBand="-1" classificationMin="-2.3" classificationMax="22">
   <rastershader>
    <colorrampshader colorRampType="DISCRETE" classificationMode="1" clip="0" minimumValue="-2.3" maximumValue="22">
      <item alpha="255" value="7.7" label="&lt;= 7.7 dB" color="#f7fbff"/>
      <item alpha="255" value="9" label="7.7-9" color="#c6dbef"/>
      <item alpha="255" value="10.5" label="9-10.5" color="#6baed6"/>
      <item alpha="255" value="12" label="10.5-12" color="#2171b5"/>
      <item alpha="255" value="inf" label="&gt; 12 dB" color="#08306b"/>
    </colorrampshader>
   </rastershader>
  </rasterrenderer>
 </pipe>
</qgis>

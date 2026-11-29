#!/bin/bash
mkdir -p probe/out
UA="Mozilla/5.0 nj-round4-map"
get(){ curl -sSL -A "$UA" --max-time 90 "$2" -o "probe/out/$1" -w "$1 %{http_code} %{size_download}\n"; }
get oz1_svc.json "https://services.arcgis.com/VTyQ9soqVukalItT/ArcGIS/rest/services/Opportunity_Zones/FeatureServer?f=json"
get oz1_l0.json "https://services.arcgis.com/VTyQ9soqVukalItT/ArcGIS/rest/services/Opportunity_Zones/FeatureServer/0?f=json"
get oz1_cnt.json "https://services.arcgis.com/VTyQ9soqVukalItT/ArcGIS/rest/services/Opportunity_Zones/FeatureServer/0/query?where=1%3D1&geometry=-75.6,38.9,-73.9,41.4&geometryType=esriGeometryEnvelope&inSR=4326&returnCountOnly=true&f=json"
get oz2p_svc.json "https://services2.arcgis.com/rwnOSbfKSwyTBcwN/ArcGIS/rest/services/Proposed_OZ_2_0_Map/FeatureServer?f=json"
get rail_svc.json "https://services1.arcgis.com/ze0XBzU1FXj94DJq/ArcGIS/rest/services/Rail_Stations_of_NJT/FeatureServer/0?f=json"
get rail_cnt.json "https://services1.arcgis.com/ze0XBzU1FXj94DJq/ArcGIS/rest/services/Rail_Stations_of_NJT/FeatureServer/0/query?where=1%3D1&returnCountOnly=true&f=json"
get lrt_svc.json "https://services1.arcgis.com/ze0XBzU1FXj94DJq/ArcGIS/rest/services/Light_Rail_Stations_of_NJT/FeatureServer/0?f=json"
get dvrpc_svc.json "https://arcgis.dvrpc.org/portal/rest/services/transportation/NJTransit_TransitStops/FeatureServer?f=json"
get dvrpc_l0.json "https://arcgis.dvrpc.org/portal/rest/services/transportation/NJTransit_TransitStops/FeatureServer/0?f=json"
get dvrpc_cnt.json "https://arcgis.dvrpc.org/portal/rest/services/transportation/NJTransit_TransitStops/FeatureServer/0/query?where=1%3D1&returnCountOnly=true&f=json"
get path_svc.json "https://services3.arcgis.com/Stu7jwuXrnM0myT0/ArcGIS/rest/services/PATH44/FeatureServer?f=json"
get tiger.json "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/Tracts_Blocks/MapServer?f=json"
get njdca_oz.html "https://www.nj.gov/dca/dlps/home/opp_zones.shtml"
get ozinvest_nj.html "https://opportunityzoneinvest.com/zones/new-jersey/"
Q='[out:json][timeout:120];area["ISO3166-2"="US-NJ"]->.nj;(node["amenity"="ferry_terminal"](area.nj);way["amenity"="ferry_terminal"](area.nj);node["railway"~"station|halt"](area.nj););out center tags;'
curl -sSL -A "$UA" --max-time 180 --data-urlencode "data=$Q" https://overpass-api.de/api/interpreter -o probe/out/osm_stations.json -w "osm_stations %{http_code} %{size_download}\n"
Q2='[out:json][timeout:120];area["ISO3166-2"="US-NJ"]->.nj;node["highway"="bus_stop"](area.nj);out count;'
curl -sSL -A "$UA" --max-time 180 --data-urlencode "data=$Q2" https://overpass-api.de/api/interpreter -o probe/out/osm_bus_count.json -w "osm_bus %{http_code} %{size_download}\n"
ls -la probe/out

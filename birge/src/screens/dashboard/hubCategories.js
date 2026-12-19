import { Building2, Compass, GraduationCap, Layers, ShoppingBag } from 'lucide-react';

// Place data itself lives in the backend catalog (GET /geo/places); this file
// only defines how hub categories are labelled and rendered.
export const HUB_CATEGORIES = [
  { id: 'all', labelKey: 'dash.cat_all', icon: Layers },
  { id: 'center', labelKey: 'dash.cat_center', icon: Building2 },
  { id: 'districts', labelKey: 'dash.cat_districts', icon: Compass },
  { id: 'markets', labelKey: 'dash.cat_markets', icon: ShoppingBag },
  { id: 'education', labelKey: 'dash.cat_education', icon: GraduationCap },
];

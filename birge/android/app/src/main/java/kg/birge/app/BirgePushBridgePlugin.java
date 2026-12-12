package kg.birge.app;

import android.content.Context;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.lang.reflect.Method;
import java.util.List;

@CapacitorPlugin(name = "BirgePushBridge")
public class BirgePushBridgePlugin extends Plugin {

    @PluginMethod
    public void isFirebaseConfigured(PluginCall call) {
        boolean configured = false;
        try {
            Context context = getContext();
            if (context != null) {
                int resId = context.getResources().getIdentifier(
                    "google_app_id",
                    "string",
                    context.getPackageName()
                );
                if (resId != 0) {
                    Class<?> firebaseAppClass = Class.forName("com.google.firebase.FirebaseApp");
                    try {
                        Method getAppsMethod = firebaseAppClass.getMethod("getApps", Context.class);
                        Object apps = getAppsMethod.invoke(null, context);
                        configured = apps instanceof List<?> && !((List<?>) apps).isEmpty();
                    } catch (NoSuchMethodException noGetApps) {
                        Method getInstanceMethod = firebaseAppClass.getMethod("getInstance");
                        configured = getInstanceMethod.invoke(null) != null;
                    }
                }
            }
        } catch (Throwable ignored) {
            configured = false;
        }
        JSObject ret = new JSObject();
        ret.put("configured", configured);
        call.resolve(ret);
    }
}

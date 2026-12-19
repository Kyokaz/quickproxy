# QuickProxy
Automates proxy creation with decimate modifiers

<img width="563" height="931" alt="image" src="https://github.com/user-attachments/assets/a8c30bee-b924-4666-87f2-95d48fb9b627" />


QuickProxy allows you to automatically create a proxy version of meshes by duplicating them into another collection and applying a decimate modifier while also removing any performance-taxing modifiers. Ideal for environment scenes.

### Auto
Auto setting makes sure to consider the poly count of the mesh and tries to decimate the object for the best possible performance while maintaining the necessary amount of detail.
### Manual
Manual allows you to set overall ratio of the decimate which will be applied to all/selected objetcs.

### How to use
1. Create a dedicated collection for the proxy and assign it accordingly.
2. Use either of the two modes (Auto or Manual)
3. There are 2 button operators to generate the proxy: Build All or Build Selected
4. Whenever you update the final mesh, you can re-run the operator again to regenerate the proxy.
5. Use the Show Proxy button to toggle the proxy visibility.

// NiceGUI can add the component after the initial HTML response. Scripts
// inserted as head HTML at that point are inert. Share in-flight downloads
// across viewers and load the viewer only once PDF.js has executed.
const scripts = new Map();

function loadScript(url) {
  if (!scripts.has(url)) {
    const loaded = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = url;
      script.onload = () => resolve();
      script.onerror = () => {
        scripts.delete(url);
        script.remove();
        reject(new Error("Could not load " + url));
      };
      document.head.appendChild(script);
    });
    scripts.set(url, loaded);
  }
  return scripts.get(url);
}

export default {
  // PDF.js needs an absolutely positioned container; the frame around it
  // takes the space and the size classes in the page layout.
  template:
    "<div class='pdfViewerFrame'><div ref='container' class='pdfViewerContainer'><div class='pdfViewer'></div></div></div>",
  props: {
    libraryUrl: String,
    viewerUrl: String,
  },
  mounted() {
    this.ready = this.createViewer();
    this.ready.catch(console.error);
  },
  beforeUnmount() {
    this.disposed = true;
    this.loadingTask?.destroy();
    this.shownTask?.destroy();
  },
  methods: {
    async createViewer() {
      await loadScript(this.libraryUrl);
      await loadScript(this.viewerUrl);
      if (this.disposed) return;
      const { EventBus, PDFLinkService, PDFViewer } = window.pdfjsViewer;
      const eventBus = new EventBus();
      const linkService = new PDFLinkService({ eventBus });
      const viewer = new PDFViewer({
        container: this.$refs.container,
        eventBus,
        linkService,
        // The read-only widget has no annotation editor or alt-text manager.
        annotationEditorMode: window.pdfjsLib.AnnotationEditorType.DISABLE,
      });
      linkService.setViewer(viewer);
      return viewer;
    },
    load_pdf(pdf_url) {
      this.loaded = this.ready.then(async (viewer) => {
        if (this.disposed) return;
        const task = window.pdfjsLib.getDocument(pdf_url);
        this.loadingTask = task;
        try {
          const pdf = await task.promise;
          if (this.disposed || task !== this.loadingTask) return;
          const previous = this.shownTask;
          this.shownTask = task;
          viewer.setDocument(pdf);
          await previous?.destroy();
          await viewer.firstPagePromise;
        } catch (exception) {
          // log the error and keep the document shown so far
          if (!this.disposed) console.error(exception);
        } finally {
          // release a failed or superseded task
          if (task !== this.shownTask) await task.destroy();
        }
      });
      return this.loaded;
    },
    async set_page(page_number) {
      const viewer = await this.ready;
      await this.loaded;
      if (!this.disposed) viewer.currentPageNumber = page_number;
    },
  },
};

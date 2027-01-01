import SwiftUI
import PDFKit

private struct ShopPDF:NSViewRepresentable {
    let file:URL
    func makeNSView(context:Context)->PDFView {
        let view=PDFView()
        view.displayMode = .singlePageContinuous
        view.document=PDFDocument(url:file)
        view.autoScales=true
        return view
    }
    func updateNSView(_ view:PDFView,context:Context) {}
}

struct ShopFilesReview:View {
    let receipt:ManufacturingReceipt
    let close:()->Void
    @State private var url:URL?
    @State private var issue:String?
    var body:some View {
        VStack(alignment:.leading,spacing:14) {
            HStack {
                Label(receipt.label,systemImage:"doc.text.magnifyingglass").font(.title2.bold())
                Text("Drawing for review").foregroundStyle(OutpacePalette.teal)
                Spacer()
                Button("Done",action:close).keyboardShortcut(.cancelAction)
            }
            HStack(alignment:.top,spacing:14) {
                Group {
                    if let url {ShopPDF(file:url)}
                    else if let issue {Text(issue).foregroundStyle(.orange)}
                    else {ProgressView()}
                }.frame(maxWidth:.infinity,maxHeight:.infinity)
                ScrollView {
                    VStack(alignment:.leading,spacing:10) {
                        Text("Check before sending").font(.headline)
                        Text("Confirm dimensions, quantity and material against the part you plan to make.")
                        if receipt.files.contains(where:{$0.ext=="dxf"}) {
                            Text("Use the PDF for dimensions. Open the DXF in your shop software and check scale and units before cutting.")
                        }
                        ManufacturingFiles(receipt:receipt)
                    }
                }.frame(width:322)
            }
        }.padding(18).background(OutpacePalette.surface).preferredColorScheme(.dark)
        .task {
            do {
                guard let file=receipt.files.first(where:{$0.ext=="pdf"}) else {throw ReviewError.invalid("This export has no drawing.")}
                let checked=try receipt.checkedURL(file)
                guard PDFDocument(url:checked)?.pageCount ?? 0 > 0 else {throw ReviewError.invalid("Unable to read this drawing. Generate it again.")}
                url=checked
            } catch {issue=error.localizedDescription}
        }
    }
}

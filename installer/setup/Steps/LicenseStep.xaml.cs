using System;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Documents;

using XXAR.Wizard;

namespace XXAR.Setup.Steps
{
    public partial class LicenseStep : UserControl
    {
        private readonly MainWindow wizard;

        public LicenseStep(MainWindow wizard)
        {
            this.wizard = wizard;
            InitializeComponent();
        }

        private void Step_Loaded(object sender, RoutedEventArgs e)
        {
            try
            {
                var license = Application.GetResourceStream(new Uri("pack://application:,,,/License.rtf"));
                using (var stream = license.Stream)
                {
                    var whole = new TextRange(LicenseText.Document.ContentStart, LicenseText.Document.ContentEnd);
                    whole.Load(stream, DataFormats.Rtf);
                }
            }
            catch (Exception ex)
            {
                Journal.Error("license load failed", ex);
            }
        }

        private void Accept_Changed(object sender, RoutedEventArgs e)
        {
            GoNext.IsEnabled = AcceptCheckbox.IsChecked == true;
        }

        private void GoPrev_Click(object sender, RoutedEventArgs e)
        {
            wizard.ShowStep(new WelcomeStep(wizard));
        }

        private void GoNext_Click(object sender, RoutedEventArgs e)
        {
            wizard.ShowStep(new DestinationStep(wizard));
        }

        private void Cancel_Click(object sender, RoutedEventArgs e)
        {
            wizard.Abandon();
        }
    }
}
